"""Group high-scoring pairs while preserving every measured relationship."""
from itertools import combinations

from django.urls import reverse


def similarity_groups(results, members, threshold, confirmed_versions=()):
    adjacency = {}
    pairs = {}
    for result in results:
        left, right = result.left_id, result.right_id
        pairs[tuple(sorted((left, right)))] = result
        if result.score >= threshold:
            adjacency.setdefault(left, set()).add(right)
            adjacency.setdefault(right, set()).add(left)

    groups = []
    remaining = set(adjacency)
    while remaining:
        component = set()
        frontier = [min(remaining)]
        while frontier:
            node = frontier.pop()
            if node in component:
                continue
            component.add(node)
            frontier.extend(adjacency[node] - component)
        remaining.difference_update(component)
        ids = sorted(component)
        group_pairs = [pairs[key] for key in combinations(ids, 2) if key in pairs]
        flagged_count = sum(pair.score >= threshold for pair in group_pairs)
        possible_count = len(ids) * (len(ids) - 1) // 2
        matrix = []
        for left in ids:
            row = []
            for right in ids:
                pair = pairs.get(tuple(sorted((left, right)))) if left != right else None
                if pair is None:
                    row.append(None)
                else:
                    flagged = pair.score >= threshold
                    decisions = {decision.version_id: decision.status for decision in pair.decisions.all()}
                    row.append({
                        "score": pair.score,
                        "flagged": flagged,
                        "comparison_url": reverse("plagiarism-comparison", args=[pair.pk]) if flagged else None,
                        "review_url": reverse("plagiarism-review", args=[pair.pk]) if flagged else None,
                        "review_states": [
                            "confirmed" if version_id in confirmed_versions else decisions.get(version_id, "pending")
                            for version_id in (members[left]["version_id"], members[right]["version_id"])
                        ],
                    })
            matrix.append(row)
        groups.append({
            "members": [members[node] for node in ids],
            "matrix": matrix,
            "flagged_count": flagged_count,
            "possible_count": possible_count,
            "all_pairs_flagged": flagged_count == possible_count,
            "min_score": min(pair.score for pair in group_pairs),
            "max_score": max(pair.score for pair in group_pairs),
        })
    return sorted(groups, key=lambda group: (-len(group["members"]), -group["max_score"]))
