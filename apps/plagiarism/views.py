from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from apps.accounts.services import get_display_name
from config.api import BusinessError, PermissionError

from .engine import matching_fragments
from .services import comparison_texts, get_similarity_result


def _highlighted_segments(text, ranges):
    position = 0
    for start, end in sorted(ranges):
        yield text[position:start], False
        yield text[start:end], True
        position = end
    yield text[position:], False


@login_required(login_url="login")
@never_cache
def comparison_page(request, result_id):
    result = get_similarity_result(result_id)
    try:
        left_text, right_text = comparison_texts(request.user, result)
    except PermissionError as exc:
        raise PermissionDenied from exc
    except BusinessError as exc:
        return render(request, "plagiarism/comparison.html", {
            "assignment": result.task.assignment,
            "message": str(exc),
        }, status=400)

    matches = matching_fragments(left_text, right_text)
    documents = []
    for side, item, text in (("left", result.left, left_text), ("right", result.right, right_text)):
        ranges = [(match[f"{side}_start"], match[f"{side}_end"]) for match in matches]
        documents.append({
            "name": get_display_name(item.version.submission.student),
            "filename": item.version.original_name,
            "version": item.version.version_no,
            "segments": list(_highlighted_segments(text, ranges)),
        })

    return render(request, "plagiarism/comparison.html", {
        "assignment": result.task.assignment,
        "score_percent": result.score * 100,
        "documents": documents,
        "has_matches": bool(matches),
    })
