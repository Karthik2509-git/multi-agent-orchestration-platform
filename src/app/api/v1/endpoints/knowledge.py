"""RAG & Knowledge base management and query endpoints."""

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from src.app.auth import (
    AuthenticatedUser,
    Permission,
    get_ownership_service,
    require_permission,
    verify_resource_access,
)
from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.models.schemas.knowledge import (
    DocumentDeleteResponse,
    DocumentIngestResponse,
    DocumentIngestTextRequest,
    DocumentListItem,
    DocumentListResponse,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeSearchResultItem,
    KnowledgeStatsResponse,
)
from src.app.rag.ingestion import DocumentLoader
from src.app.rag.service import RAGService, get_rag_service

logger = get_logger(__name__)

router = APIRouter()

UPLOAD_STREAM_CHUNK_BYTES = 65_536


def _apply_knowledge_scope(
    filter_metadata: Optional[Dict[str, Any]],
    current_user: AuthenticatedUser,
) -> Optional[Dict[str, Any]]:
    """Scope retrieval filters by tenant/ownership for non-admin or real-auth callers."""
    scoped = dict(filter_metadata or {})
    if current_user.auth_method != "dev":
        scoped["tenant_id"] = current_user.tenant_id
    if not current_user.is_admin:
        scoped["owner_id"] = current_user.user_id
    return scoped or None


@router.post(
    "/documents",
    response_model=DocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest Text Content",
    description="Ingest raw text or markdown content into the knowledge vector store.",
)
async def ingest_text(
    request: DocumentIngestTextRequest,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_WRITE)),
    rag_service: RAGService = Depends(get_rag_service),
    settings: Settings = Depends(get_settings),
) -> DocumentIngestResponse:
    """Ingest raw text into the knowledge base."""
    try:
        metadata = dict(request.metadata or {})
        metadata["owner_id"] = current_user.user_id
        metadata["tenant_id"] = current_user.tenant_id
        doc = await rag_service.ingest_text(
            content=request.content,
            filename=request.filename,
            metadata=metadata,
        )
        await get_ownership_service().register_owner(
            "document",
            doc.id,
            owner_id=current_user.user_id,
            tenant_id=current_user.tenant_id,
            settings=settings,
        )
        return DocumentIngestResponse(
            document_id=doc.id,
            filename=doc.filename,
            message="Document text successfully ingested and indexed.",
            created_at=doc.created_at,
        )
    except ValueError as val_err:
        logger.warning("Document text validation error: %s", val_err)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(val_err),
        ) from val_err
    except Exception as e:
        logger.exception("Failed to ingest document text: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Document ingestion failed due to an internal server error.",
        ) from e


@router.post(
    "/documents/upload",
    response_model=DocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and Ingest Document File",
    description="Upload a .txt, .md, or .pdf file for chunking, embedding, and vector indexing.",
)
async def upload_document_file(
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_WRITE)),
    rag_service: RAGService = Depends(get_rag_service),
    settings: Settings = Depends(get_settings),
) -> DocumentIngestResponse:
    """Upload and ingest a file into the knowledge base with bounded streaming read."""
    try:
        safe_filename = DocumentLoader.sanitize_filename(file.filename, default="uploaded_file")
        ext = Path(safe_filename).suffix.lower()
        if ext not in DocumentLoader.SUPPORTED_EXTENSIONS:
            fmts = sorted(DocumentLoader.SUPPORTED_EXTENSIONS)
            raise ValueError(f"Unsupported file format '{ext}'. Supported formats: {fmts}")

        max_bytes = rag_service.loader.max_file_size_bytes
        chunks: list[bytes] = []
        total_bytes = 0

        while True:
            chunk = await file.read(UPLOAD_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Uploaded file exceeds maximum allowed size ({max_bytes} bytes).",
                )
            chunks.append(chunk)

        content_bytes = b"".join(chunks)
        doc = await rag_service.ingest_file(
            file_path_or_buffer=content_bytes,
            filename=safe_filename,
            metadata={
                "owner_id": current_user.user_id,
                "tenant_id": current_user.tenant_id,
            },
        )
        await get_ownership_service().register_owner(
            "document",
            doc.id,
            owner_id=current_user.user_id,
            tenant_id=current_user.tenant_id,
            settings=settings,
        )
        return DocumentIngestResponse(
            document_id=doc.id,
            filename=doc.filename,
            message=f"File '{safe_filename}' successfully ingested and indexed.",
            created_at=doc.created_at,
        )
    except HTTPException:
        raise
    except ValueError as val_err:
        logger.warning("File upload validation failed: %s", val_err)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File ingestion failed: {str(val_err)}",
        ) from val_err
    except Exception as e:
        logger.exception("Failed to upload and ingest file: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="File ingestion failed due to an internal server error.",
        ) from e
    finally:
        await file.close()


@router.get(
    "/documents",
    response_model=DocumentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List Ingested Documents",
    description="List all distinct documents indexed in the knowledge base.",
)
async def list_documents(
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_READ)),
    rag_service: RAGService = Depends(get_rag_service),
) -> DocumentListResponse:
    """List indexed documents."""
    docs = await rag_service.list_documents()
    if current_user.auth_method != "dev":
        docs = [d for d in docs if d.get("tenant_id") == current_user.tenant_id]
    if not current_user.is_admin:
        docs = [d for d in docs if d.get("owner_id") == current_user.user_id]
    items = [
        DocumentListItem(
            document_id=d["document_id"],
            filename=d.get("filename", "unknown"),
            source=d.get("source", "unknown"),
            file_type=d.get("file_type", ".txt"),
            page_count=d.get("page_count", 1),
            chunk_count=d.get("chunk_count", 0),
            created_at=d.get("created_at"),
        )
        for d in docs
    ]
    return DocumentListResponse(documents=items, total=len(items))


@router.delete(
    "/documents/{document_id}",
    response_model=DocumentDeleteResponse,
    status_code=status.HTTP_200_OK,
    summary="Delete Document",
    description="Delete all chunks and vectors associated with a document ID.",
)
async def delete_document(
    document_id: str,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_DELETE)),
    rag_service: RAGService = Depends(get_rag_service),
    settings: Settings = Depends(get_settings),
) -> DocumentDeleteResponse:
    """Delete a document from the knowledge base."""
    ownership = get_ownership_service()
    owner_record = await ownership.get_owner("document", document_id, settings=settings)
    if owner_record is not None:
        verify_resource_access(
            current_user,
            owner_record.owner_id,
            owner_record.tenant_id,
            resource_label="document",
        )
    else:
        docs = await rag_service.list_documents()
        matching = next((d for d in docs if d.get("document_id") == document_id), None)
        if matching is not None and (
            matching.get("owner_id") or matching.get("tenant_id") or not current_user.is_admin
        ):
            verify_resource_access(
                current_user,
                matching.get("owner_id"),
                matching.get("tenant_id"),
                resource_label="document",
            )

    count = await rag_service.delete_document(document_id)
    if count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found.",
        )
    await ownership.delete_owner("document", document_id, settings=settings)
    return DocumentDeleteResponse(
        document_id=document_id,
        chunks_deleted=count,
        message=f"Successfully deleted {count} chunks for document '{document_id}'.",
    )


@router.post(
    "/search",
    response_model=KnowledgeSearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Search Knowledge Base",
    description="Retrieve relevant document chunks using hybrid RRF, BM25, or dense search.",
)
async def search_knowledge(
    request: KnowledgeSearchRequest,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_READ)),
    rag_service: RAGService = Depends(get_rag_service),
) -> KnowledgeSearchResponse:
    """Execute hybrid retrieval search."""
    try:
        scoped_filter = _apply_knowledge_scope(request.filter_metadata, current_user)
        results = await rag_service.retrieve(
            query=request.query,
            top_k=request.top_k,
            filter_metadata=scoped_filter,
            strategy=request.strategy,
        )
        items = [
            KnowledgeSearchResultItem(
                chunk_id=r.chunk_id,
                document_id=r.document_id,
                source=r.metadata.get("source", r.metadata.get("filename", "unknown")),
                page_number=r.metadata.get("page_number"),
                score=r.score,
                source_type=r.source_type,
                content=r.content,
            )
            for r in results
        ]
        return KnowledgeSearchResponse(
            query=request.query,
            count=len(items),
            results=items,
        )
    except ValueError as val_err:
        logger.warning("Knowledge search validation failed: %s", val_err)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(val_err),
        ) from val_err
    except Exception as e:
        logger.exception("Search failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Knowledge search failed due to an internal server error.",
        ) from e


@router.post(
    "/query",
    response_model=KnowledgeQueryResponse,
    status_code=status.HTTP_200_OK,
    summary="Grounded Question Answering",
    description="Answer questions grounded in retrieved documents with verified source citations.",
)
async def query_knowledge(
    request: KnowledgeQueryRequest,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_READ)),
    rag_service: RAGService = Depends(get_rag_service),
) -> KnowledgeQueryResponse:
    """Execute grounded RAG query with citations."""
    try:
        scoped_filter = _apply_knowledge_scope(request.filter_metadata, current_user)
        response_dict = await rag_service.query(
            query_text=request.query,
            top_k=request.top_k,
            filter_metadata=scoped_filter,
            system_prompt=request.system_prompt,
        )
        return KnowledgeQueryResponse(**response_dict)
    except ValueError as val_err:
        logger.warning("Knowledge query validation failed: %s", val_err)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(val_err),
        ) from val_err
    except Exception as e:
        logger.exception("Knowledge query failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Knowledge query failed due to an internal server error.",
        ) from e


@router.get(
    "/stats",
    response_model=KnowledgeStatsResponse,
    status_code=status.HTTP_200_OK,
    summary="Knowledge Base Statistics",
    description="Return summary metrics for the vector store and embedding provider.",
)
async def get_knowledge_stats(
    current_user: AuthenticatedUser = Depends(require_permission(Permission.KNOWLEDGE_READ)),
    rag_service: RAGService = Depends(get_rag_service),
) -> KnowledgeStatsResponse:
    """Return knowledge base stats."""
    stats = await rag_service.get_stats()
    if current_user.auth_method != "dev" or not current_user.is_admin:
        docs = await rag_service.list_documents()
        if current_user.auth_method != "dev":
            docs = [d for d in docs if d.get("tenant_id") == current_user.tenant_id]
        if not current_user.is_admin:
            docs = [d for d in docs if d.get("owner_id") == current_user.user_id]
        stats["total_documents"] = len(docs)
        stats["total_chunks"] = sum(int(d.get("chunk_count", 0)) for d in docs)
    return KnowledgeStatsResponse(**stats)
