"""Yarrow's OCR cluster on Modal: the ocr_cluster/x86 stack in one GPU container.

    worker --HTTPS, Bearer <proxy token>--> hybrid-gateway :8080 (the web endpoint)
                                              -> ort-structure :8081 (localhost)
                                              -> SGLang PaddleOCR-VL :8000 (localhost)

It scales to zero: an idle container shuts down after SCALEDOWN_WINDOW, and
the next page waits for a cold start (SGLang and the ONNX models loading).
"""

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import modal

SHARED = Path(__file__).resolve().parent.parent / "shared"

SGLANG_IMAGE = "lmsysorg/sglang:v0.5.22-cu130-runtime@sha256:c3d99f078c329a5b2d0c0c02c4237cf8b0dcd1dc6f875a943ae163c1720854cb"

GPU = "L4"
SCALEDOWN_WINDOW = 20 * 60       # 20 minutes before the container shuts down
MAX_CONTAINERS = 1              # maximum number of GPU containers
MAX_INPUTS = 32                 # maximum pages that can be queued

VLM_PORT = 8000
STRUCTURE_PORT = 8081
GATEWAY_PORT = 8080

VENV = "/opt/ocr"
SITE_PACKAGES = f"{VENV}/lib/python3.11/site-packages"
HF_CACHE = "/vol/hf-cache"

image = (
    modal.Image.from_registry(SGLANG_IMAGE)
    .entrypoint([])
    # Ensure the virtual environment can see system site packages
    .run_commands(
        "sed -i 's/^include-system-site-packages = false/include-system-site-packages = true/'"
        ' "$(python -c "import sys; print(sys.prefix)")/pyvenv.cfg"',
        'python -c "import grpclib"',
    )
    .apt_install("curl", "ca-certificates")
    .run_commands(
        "pip install uv",
        f"uv venv {VENV} --python 3.11",
        f"VIRTUAL_ENV={VENV} uv pip install"
        ' "onnxruntime-gpu==1.29.0" "nvidia-cublas~=13.0" "nvidia-cuda-runtime~=13.0"'
        ' "nvidia-curand~=10.0" "nvidia-cudnn-cu13~=9.0"'
        ' numpy opencv-python-headless pillow pyclipper fastapi "uvicorn[standard]" httpx==0.28.1',
    )
    # The five pinned ONNX models, md5-verified at build time as in the Dockerfile
    .add_local_file(SHARED / "ort-structure" / "MODELS_PINNED.md5", "/opt/ort/MODELS_PINNED.md5", copy=True)
    .add_local_file(SHARED / "ort-structure" / "download_models.py", "/opt/ort/download_models.py", copy=True)
    .run_commands(f"{VENV}/bin/python /opt/ort/download_models.py")
    .env({"HF_HUB_CACHE": f"{HF_CACHE}/hub"})
    .add_local_dir(SHARED / "ort-structure" / "ort_structure", "/app/ort_structure")
    .add_local_file(SHARED / "hybrid_gateway.py", "/app/hybrid_gateway.py")
    .add_local_file(SHARED / "otsl.py", "/app/otsl.py")
)

# PaddleOCR-VL's weights that are kept across cold starts
hf_cache = modal.Volume.from_name("yarrow-ocr-hf-cache", create_if_missing=True)

app = modal.App("yarrow-ocr")


def _wait_ready(url, process, name, timeout):
    """Block until url answers 200 or the process exits."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{name} exited with code {process.returncode} before it was ready")
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except Exception:
            # Not ready yet
            pass
        time.sleep(2)
    raise TimeoutError(f"{name} was not ready within {timeout}s ({url})")


@app.cls(
    image=image,
    gpu=GPU,
    volumes={HF_CACHE: hf_cache},
    # STRUCTURE_API_KEY, MODEL_NAME and MODEL_VERSION
    secrets=[modal.Secret.from_name("yarrow-ocr")],
    scaledown_window=SCALEDOWN_WINDOW,
    max_containers=MAX_CONTAINERS,
    # Timeout for individual requests to the container in seconds
    timeout=10 * 60,
    # Startup timeout covers loading SGLang and the five ONNX models on a cold start
    startup_timeout=20 * 60,
)
@modal.concurrent(max_inputs=MAX_INPUTS)
class OcrCluster:
    @modal.enter()
    def start_backends(self):
        self.vlm = subprocess.Popen(
            [
                "python3", "-m", "sglang.launch_server",
                "--model-path=PaddlePaddle/PaddleOCR-VL",
                "--served-model-name=PaddleOCR-VL-0.9B",
                "--host=127.0.0.1",
                f"--port={VLM_PORT}",
                "--trust-remote-code",
                "--context-length=16384",
                "--max-running-requests=16",
                "--mem-fraction-static=0.4",
                "--disable-radix-cache",
            ]
        )

        self.structure = subprocess.Popen(
            [
                f"{VENV}/bin/python", "-m", "uvicorn", "ort_structure.server:app",
                "--host", "127.0.0.1", "--port", str(STRUCTURE_PORT), "--workers", "1",
            ],
            cwd="/app",
            env={
                **os.environ,
                "LD_LIBRARY_PATH": f"{SITE_PACKAGES}/nvidia/cu13/lib:{SITE_PACKAGES}/nvidia/cudnn/lib",
                "CUDA_DEVICE_ID": "0",
                "MODEL_DIR": "/opt/ort/models",
                "ORT_MEM_CAP": "0",
            },
        )

        # Both load at once; the slower one decides the cold start
        _wait_ready(f"http://127.0.0.1:{STRUCTURE_PORT}/ready", self.structure, "ort-structure", 15 * 60)
        _wait_ready(f"http://127.0.0.1:{VLM_PORT}/health", self.vlm, "SGLang", 15 * 60)

    @modal.exit()
    def stop_backends(self):
        for process in (self.vlm, self.structure):
            process.terminate()

    @modal.web_server(GATEWAY_PORT, startup_timeout=60, requires_proxy_auth=True)
    def gateway(self):
        subprocess.Popen(
            [f"{VENV}/bin/python", "hybrid_gateway.py"],
            cwd="/app",
            env={
                **os.environ,
                "PORT": str(GATEWAY_PORT),
                "VLM_URL": f"http://127.0.0.1:{VLM_PORT}/v1",
                "STRUCTURE_GATEWAY_URL": f"http://127.0.0.1:{STRUCTURE_PORT}/layout-parsing",
                "VLM_MAX_INFLIGHT": "16",
                "VLM_MAX_COMPLETION_TOKENS": "8192",
                "VLM_JPEG_QUALITY": "75",
                "STRUCTURE_MAX_INFLIGHT": "2",
                "STRUCTURE_QUEUE_TIMEOUT": "120",
                "GATEWAY_DEADLINE": "480",
                "REQUEST_TIMEOUT": "300",
                # Single-GPU Modal containers stay on the default route until a
                # second VLM fits beside SGLang + ort-structure (US-87).
                "VLM_ROUTES": json.dumps(
                    {
                        "default": {
                            "url": f"http://127.0.0.1:{VLM_PORT}/v1",
                            "model": "PaddleOCR-VL-0.9B",
                            "model_name": os.environ.get(
                                "MODEL_NAME", "PP-StructureV3+PaddleOCR-VL"
                            ),
                            "model_version": os.environ.get(
                                "MODEL_VERSION", "3.2.0+vl-0.9b"
                            ),
                            "languages": ["en"],
                        }
                    }
                ),
            },
        )
