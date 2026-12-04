from collections import defaultdict, deque

from lib.clock import parse_utc
from lib.runevent import column_lineage_facet, dataset, to_wire
from lib.types import ColumnEdge, ColumnRef, DatasetRef, ImpactResult, RunContext


def reachable(origin: ColumnRef, edges: set[ColumnEdge]) -> dict[ColumnRef, list[ColumnRef]]:
    """Cấp sẵn: duyệt theo chiều rộng, trả {cột tới được: đường đi từ origin}, kể cả origin."""
    neighbors = defaultdict(list)
    for edge in sorted(edges):
        neighbors[edge.source].append(edge.target)
    visited = {origin: [origin]}
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        for child in neighbors[node]:
            if child not in visited:
                visited[child] = visited[node] + [child]
                queue.append(child)
    return visited


def build_run_event(context: RunContext, event_type: str, inputs: list[DatasetRef],
                    outputs: list[DatasetRef], column_edges: list[ColumnEdge]) -> dict:
    """Nhận ngữ cảnh run, loại sự kiện, danh sách dataset vào, ra và cạnh cấp cột.
    Trả đối tượng RunEvent hợp lệ theo schema OpenLineage kèm facet thích hợp.
    FAIL và START không công bố output thành công. Dataset thiếu version bỏ qua facet version.
    Một job thành công có 2 sự kiện chung runId, START và COMPLETE, với input có thể mang delta:14.
    Helper: dataset(ref) hoặc dataset(ref, column_lineage_facet(ref, column_edges)) và
    to_wire(context, event_type, inputs, outputs). dataset tự thêm facet version khi ref.version có giá trị.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    if event_type not in {"START", "COMPLETE", "FAIL"}:
        raise ValueError("Loại sự kiện lineage chưa được hỗ trợ")
    sources = [dataset(ref) for ref in sorted(inputs)]

    if event_type == "START" or event_type == "FAIL": output = []
    else:
        output = [dataset(ref, column_lineage_facet(ref, column_edges)) for ref in sorted(outputs)]

    return to_wire(context, event_type, sources, output)


def trace_impact(events: list[dict], origin: ColumnRef, run_ids: set[str],
                 expected_edges: set[ColumnEdge]) -> ImpactResult:
    """Nhận RunEvent, cột gốc, tập runId của lô và tập cạnh kỳ vọng.
    Trả ImpactResult(coverage, observed_edges, impacts, paths):
    coverage là chuỗi "n/m"; observed_edges là danh sách ColumnEdge không trùng, đã sắp xếp;
    impacts là {"serving.orders_agent/order_status": "CONFIRMED_IMPACT" hoặc "POSSIBLE_IMPACT"},
    khóa dạng "<dataset>/<field>", không gồm origin; paths cùng khóa, giá trị là list[ColumnRef].
    Hàm reachable ở trên đã cấp phần duyệt đồ thị.
    Bỏ run thiếu terminal thành công. Đồ thị có thể lặp cạnh hoặc có chu trình.
    Quan sát 2 trong 3 cạnh kỳ vọng cho độ phủ 2/3. Đường phụ thuộc cạnh thiếu chỉ có thể là POSSIBLE_IMPACT.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58, Ch7 s75–s77 và s96.
    """
    run_list = defaultdict(list)
    for event in events:
        if event["run"]["runId"] in run_ids:
            run_list[event["run"]["runId"]].append(event)

    observed_edges = set()
    for run in run_list.values():
        run_sorted = sorted(run, key=lambda event: parse_utc(event["eventTime"]))
        if len(run_sorted) == 2:
            first, last = run_sorted[0], run_sorted[1]
            if first["eventType"] != "START" or last["eventType"] != "COMPLETE": continue
        else: continue

        start_job = first["job"]
        complete_job = last["job"]

        if start_job["namespace"] != complete_job["namespace"] or start_job["name"] != complete_job["name"]: continue

        for output in last.get("outputs", []):
            fields = output.get("facets", {}).get("columnLineage", {}).get("fields", {})
            for name, spec in fields.items():
                target = ColumnRef(output["namespace"], output["name"], name)
                for input in spec.get("inputFields", []):
                    source = ColumnRef(input["namespace"], input["name"], input["field"])
                    observed_edges.add(ColumnEdge(source, target))


    impact_confirmed = reachable(origin, observed_edges)
    impact_possible = reachable(origin, observed_edges | expected_edges)
    impact = {}
    paths = {}

    for column in sorted(impact_possible):
        if column != origin:
            key = f"{column.name}/{column.field}"
            if column in impact_confirmed: impact[key] = "CONFIRMED_IMPACT"
            else: impact[key] = "POSSIBLE_IMPACT"
            paths[key] = impact_confirmed.get(column, impact_possible.get(column))

    coverage = f"{len(observed_edges & expected_edges)}/{len(expected_edges)}"
    return ImpactResult(coverage, sorted(observed_edges), impact, paths)


