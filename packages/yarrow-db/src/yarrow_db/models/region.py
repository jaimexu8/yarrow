import enum
import uuid

from sqlalchemy import Boolean, Column, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .base import Base


class RegionType(str, enum.Enum):
    HEADER = "header"
    PARAGRAPH = "paragraph"
    FIGURE = "figure"
    TABLE = "table"
    FOOTER = "footer"
    PAGE_NUMBER = "page_number"


PAGE_ARTIFACT_TYPES = frozenset(
    {
        RegionType.HEADER.value,
        RegionType.FOOTER.value,
        RegionType.PAGE_NUMBER.value,
    }
)


class Region(Base):
    __tablename__ = "regions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    page_id = Column(
        UUID(as_uuid=True), ForeignKey("pages.id"), nullable=False, index=True
    )
    page_number = Column(Integer)
    reading_order = Column(Integer)
    region_type = Column(
        Enum(
            "header",
            "paragraph",
            "figure",
            "table",
            "footer",
            "page_number",
            name="region_type_enum",
            create_constraint=False,
        )
    )
    is_artifact = Column(Boolean, nullable=False, default=False, server_default="false")
    x0 = Column(Float)
    y0 = Column(Float)
    x1 = Column(Float)
    y1 = Column(Float)
    confidence = Column(Float)

    page = relationship("Page")


class RegionText(Base):
    __tablename__ = "region_texts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    region_id = Column(UUID(as_uuid=True), ForeignKey("regions.id"), nullable=False)
    # The active text: the raw OCR output until a user corrects it, then the
    # correction. The raw OCR output is preserved verbatim in original_text so
    # corrections can be reverted and diffed
    text_content = Column(String)
    original_text = Column(Text)
    confidence = Column(Float)

    region = relationship("Region")


class RegionImage(Base):
    __tablename__ = "region_images"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    region_id = Column(UUID(as_uuid=True), ForeignKey("regions.id"), nullable=False)
    image_key = Column(String)
    # The figure_title region text that captions this image, if any
    caption_id = Column(
        UUID(as_uuid=True),
        ForeignKey("region_texts.id", ondelete="SET NULL"),
        nullable=True,
    )

    caption = relationship("RegionText", foreign_keys=[caption_id])
    region = relationship("Region")
