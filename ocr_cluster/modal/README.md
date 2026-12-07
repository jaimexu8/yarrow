# OCR cluster on Modal

`yarrow_ocr.py` runs the `ocr_cluster/x86` stack (hybrid-gateway, ort-structure
and SGLang PaddleOCR-VL) in one Modal GPU container. It stops itself after
5 idle minutes, and the next request waits for a cold start while the models load.

## One-time setup

1. Install and log in: `pip install modal`, then `modal setup`.
2. Create the secret the services read:

    ```bash
    modal secret create yarrow-ocr STRUCTURE_API_KEY=<random string> MODEL_NAME=<name> MODEL_VERSION=<version>
    ```

3. Create a proxy token for the worker, under Settings > Proxy Tokens
   in the Modal dashboard. It has a token id (`wk-...`) and a secret (`ws-...`).
4. In the backend .env file, replace the environment variables with the following value:
    ```
    INFERENCE_SERVICE_URL=<Modal-web-endpoint>/layout-parsing
    INFERENCE_API_KEY=<Modal-Key>.<Modal-Secret>
    MODAL_KEY=<Modal-Key>
    MODAL_SECRET=<Modal-Secret>
    ```

## Run the OCR service

Run the OCR service temporarily:
```bash
modal serve ocr_cluster/modal/yarrow_ocr.py
```

Deploy the OCR service:
```bash
modal deploy ocr_cluster/modal/yarrow_ocr.py
```

## Things to know

- The first page after an idle period waits for SGLang and the ONNX models to load, several minutes on the first ever start (the VLM weights download into the `yarrow-ocr-hf-cache` volume) and less after that. The worker's `INFERENCE_TIMEOUT_SECONDS` (900 s) covers it.
- Every request, including `/health`, wakes the GPU container. Leave it out of `INFERENCE_HEALTH_TARGETS`, or it will never scale to zero.
- Cost is per second of GPU time while a container runs, including the
  5-minute idle window (`SCALEDOWN_WINDOW`).
