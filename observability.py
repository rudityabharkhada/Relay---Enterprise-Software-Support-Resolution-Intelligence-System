"""Langfuse tracing for Relay support turns."""
import logging
import os
from contextlib import ExitStack, contextmanager
from functools import lru_cache

from langfuse import get_client
from rag_scores import DESCRIPTIONS, evaluate_rag

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _client():
    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        return get_client()
    return None


@contextmanager
def observation(name, kind="span", *, input_text=None):
    fields = {"metadata": {}}
    stack = ExitStack()
    span = None
    try:
        client = _client()
        if client is not None:
            span = stack.enter_context(client.start_as_current_observation(name=name, as_type=kind, input=input_text))
    except Exception:
        logger.warning("Could not start Langfuse observation %s", name)

    outcome = {}
    try:
        yield fields
    except BaseException as error:
        fields.setdefault("output", {"error_type": type(error).__name__})
        outcome = {"level": "ERROR", "status_message": type(error).__name__}
        raise
    finally:
        try:
            if span is not None:
                span.update(**fields, **outcome)
        except Exception:
            logger.warning("Could not update Langfuse observation %s", name)
        finally:
            # Close without passing the exception payload or traceback to the exporter.
            try:
                stack.close()
            except Exception:
                logger.warning("Could not finish Langfuse observation %s", name)


def flush_traces():
    try:
        client = _client()
        if client is not None:
            client.flush()
    except Exception:
        logger.warning("Could not flush Langfuse traces")


def record_rag_scores(trace_fields, retrieval, result):
    if "sources" not in retrieval:
        trace_fields["metadata"]["rag_evaluation"] = {"status": "not_applicable", "reason": "no answer retrieval"}
        return
    try:
        client = _client()
        if client is None or not client.get_current_trace_id():
            return
        scores, metadata = evaluate_rag(retrieval["query"], retrieval["sources"],
                                        result["steps"], result["answer_citations"],
                                        documentation_only=result["route"] == "RAG")
        unavailable = {name: "no labeled reference" if name in {"answer_relevance", "context_precision", "context_recall"}
                       else "no documentation steps" if name == "faithfulness" else "no retrieved passages"
                       for name in DESCRIPTIONS if name not in scores}
        trace_fields["metadata"]["rag_evaluation"] = {**metadata, "scores": scores, "unavailable": unavailable}
        for name, value in scores.items():
            client.score_current_trace(name=name, value=value, data_type="NUMERIC",
                                       comment=DESCRIPTIONS[name], metadata=metadata)
    except Exception:
        logger.warning("Could not record Langfuse RAG scores")
