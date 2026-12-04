from imaplib import Literal
from unittest import case

from lib.types import BatchAction, RuleResult, RuleSpec


def summarize_rule(rule: RuleSpec, eligible_count: int, bad_ids: list[str]) -> RuleResult:
    """Nhận đặc tả rule, số đơn vị đủ điều kiện và danh sách ID lỗi có thể lặp.
    Trả RuleResult có ID chuẩn hóa, tỷ lệ đạt, outcome, severity và action.
    Mẫu số 0 cho NO_DATA và tỷ lệ None. Báo lỗi nếu số ID lỗi phân biệt vượt mẫu số.
    Q01 có 2/3 đơn vị lỗi, tỷ lệ đạt là 1/3. Q06 có 1/20 đơn vị lỗi vẫn đạt 0,95.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch2 s9–s19 và Ch3 s20–s31.
    """

    unique_bad_ids = sorted(set(bad_ids))
    if len(unique_bad_ids) > eligible_count: raise ValueError
    if eligible_count == 0:
        pass_rate = None
        outcome = "NO_DATA"
    else:
        pass_rate = (eligible_count - len(unique_bad_ids)) / eligible_count
        outcome = "PASS" if ((eligible_count - len(unique_bad_ids)) * 100 >= rule.threshold * eligible_count) else "FAIL"

    if outcome == "NO_DATA":
        if rule.severity == "WARN": action: BatchAction = "WARN"
        else: action: BatchAction = "HOLD"
    elif outcome == "FAIL": action = rule.action
    else: action: BatchAction = "PASS"

    result = RuleResult(rule.rule_id, eligible_count, unique_bad_ids, severity=rule.severity, action=action, outcome=outcome, pass_rate=pass_rate)

    return result

def decide_action(results: list[RuleResult]) -> BatchAction:
    """Nhận danh sách RuleResult của cùng lô.
    Trả BatchAction nghiêm trọng nhất theo thứ tự của rule.
    Danh sách rỗng trả PASS.
    Một kết quả WARN và một kết quả QUARANTINE cho action QUARANTINE.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch2 s9–s19 và Ch3 s20–s31.
    """
    severity = {
        "PASS": 0,
        "WARN": 1,
        "QUARANTINE": 2,
        "HOLD": 3
    }

    highest_severity = 0
    highest_action: BatchAction = "PASS"
    if len(results) == 0:
        pass
    else:
        for result in results:
            if severity[result.action] > highest_severity:
                highest_severity = severity[result.action]

    highest_action_str = next((k for k, v in severity.items() if v == highest_severity))
    highest_action: BatchAction = highest_action_str

    return highest_action

