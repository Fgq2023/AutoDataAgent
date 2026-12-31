"""Post-hoc key audit for the frozen G01–G08 first SQL plans only.

This is an offline diagnostic, never an online verification signal. It relies
on the original outer SELECT COUNT(*) AS value projections and table aliases.
No target memberships, model outputs or review decisions are stored here.
"""
from collections import defaultdict
from datetime import datetime
import re


def audit(db, plans):
    """Compare each recorded SQL selection to independently enumerated keys.

    Use a read-only SQLite connection to the frozen natural3 snapshot. Only
    trusted, already reviewed first SQL statements are accepted as input.
    """
    start_day = datetime(2015, 1, 1)
    end_day = datetime(2015, 1, 2)
    expected = {f"G{i:02d}": set() for i in range(1, 9)}
    comments = defaultdict(list)
    for repo, issue, who, stamp in db.execute(
        "SELECT repo_id,issue_id,commenter_id,commented_at FROM comments"
    ):
        at = datetime.fromisoformat(stamp)
        if not start_day <= at < end_day:
            raise ValueError("Comment outside the assumed day")
        comments[repo, issue].append((who, at))

    issues = defaultdict(list)
    for seq, repo, issue, author, opened, closed, snapshot in db.execute(
        "SELECT close_id,repo_id,issue_id,author_id,opened_at,closed_at,"
        "snapshot_comments FROM closures"
    ):
        if closed is None:
            expected["G03"].add((seq,))
            continue
        begin, end = datetime.fromisoformat(opened), datetime.fromisoformat(closed)
        if begin > end or not start_day <= end < end_day:
            raise ValueError("Invalid closure interval for this audit")
        events = comments[repo, issue]
        prior = {who for who, at in events if begin <= at < end}
        external = prior - {author}
        tied_external = any(who != author and at == end for who, at in events)
        matches = (
            not external,
            not external and begin >= start_day,
            not external and begin < start_day,
            snapshot == 0 and bool(prior),
            bool(prior) and not external,
            tied_external and not external,
            len(external) >= 2,
        )
        for i, hit in enumerate(matches, 1):
            if hit:
                expected[f"G{i:02d}"].add((seq,))
        issues[repo, issue].append((end, begin, author, bool(external)))

    for key, events in issues.items():
        if len(events) < 2:
            continue
        # Validate the MIN(author_id), MIN(opened_at) assumptions in G08.
        if len({(begin, author) for _, begin, author, _ in events}) != 1:
            raise ValueError("G08 assumes stable issue creation time and author")
        last = max(e[0] for e in events)
        if any(end == last and hit for end, _, _, hit in events):
            expected["G08"].add(key)

    results = {}
    for q, reference in expected.items():
        projection = "i.repo_id,i.issue_id" if q == "G08" else "c.close_id"
        sql, changed = re.subn(
            r"^\s*SELECT\s+COUNT\(\*\)\s+AS\s+value\s+FROM\s+",
            f"SELECT {projection} FROM ", plans[q], count=1, flags=re.IGNORECASE
        )
        if changed != 1:
            raise ValueError(f"{q}: unexpected first-plan projection")
        rows = [tuple(r) for r in db.execute(sql)]
        keys = set(rows)
        results[q] = dict(size=len(keys), duplicate=len(rows)-len(keys),
                          difference=len(keys ^ reference))
    return results
