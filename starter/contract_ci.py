from typing import Literal

from lib.contracts import (contract_columns, contract_primary_key, enum, fixture_valid, logical_type,
                           migration_matches, valid_contract, version)
from lib.types import Approval, Change, CiResult, Contract, Migration, Ownership


def classify_changes(base: Contract, proposed: Contract) -> list[Change]:
    """Nhận hợp đồng ODCS base và candidate đã đọc.
    Trả danh sách Change có trường, dạng thay đổi và mức tương thích.
    Đổi tên được biểu diễn bằng hai thay đổi. Xét cả enum, khóa chính và mô tả.
    Đổi status thành order_status từ 1.4.0 lên 1.5.0 tạo 2 thay đổi phá tương thích.
    kind thuộc REMOVE, ADD, TYPE, REQUIRED, ENUM, DESCRIPTION, CLASSIFICATION, PRIMARY_KEY.
    classification là BREAKING hoặc COMPATIBLE theo docs/CONTRACT_RULES.md.
    Phần cột mất và cột thêm đã cấp sẵn. Cần bổ sung cột chung và khóa chính.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    old, new = contract_columns(base), contract_columns(proposed)
    changes = []
    for field in sorted(old.keys() - new.keys()):
        changes.append(Change(field, "REMOVE", "BREAKING", old[field]))
    for field in sorted(new.keys() - old.keys()):
        classification = "BREAKING" if new[field].get("required") else "COMPATIBLE"
        changes.append(Change(field, "ADD", classification, after=new[field]))
    # Cột chung: dùng logical_type, enum, required, description, classification.
    # Khóa chính: so contract_primary_key(base) với contract_primary_key(proposed).

    for field in sorted(old.keys() & new.keys()):
        if logical_type(new[field]) == logical_type(old[field]): continue
        if logical_type(new[field]) == "bigint" and logical_type(old[field]) == "int": changed_type = "COMPATIBLE"
        else: changed_type = "BREAKING"

        changes.append(Change(field, "TYPE", changed_type, after=new[field]))

    for field in sorted(old.keys() & new.keys()):
        if new[field].get("required") and old[field].get("required"): continue
        if not new[field].get("required") and not old[field].get("required"): continue
        if new[field].get("required") and not old[field].get("required"):
            required = "BREAKING"
        else:
            required = "COMPATIBLE"
        changes.append(Change(field, "REQUIRED", required, after=new[field]))


    for field in sorted(old.keys() & new.keys()):
        old_enum = enum(old[field])
        new_enum = enum(new[field])

        if old_enum is not None and new_enum is not None:
            old_values = set(old_enum)
            new_values = set(new_enum)

            removed = old_values - new_values
            added = new_values - old_values

            if removed: enum_compat = "BREAKING"
            elif added: enum_compat = "COMPATIBLE"
            else: continue


            changes.append(Change(field, "ENUM", enum_compat, after=new[field]))


    for field in sorted(new.keys() & old.keys()):
        if new[field].get("description") != old[field].get("description"):
            changes.append(Change(field, "DESCRIPTION", "COMPATIBLE", after=new[field]))

    for field in sorted(new.keys() & old.keys()):
        if new[field].get("classification") != old[field].get("classification"):
            changes.append(Change(field, "CLASSIFICATION", "COMPATIBLE", after=new[field]))

    for field in sorted(old.keys() & new.keys()):
        if contract_primary_key(base) != contract_primary_key(proposed):
            primary_key_compat = "BREAKING"
            changes.append(Change(field, "PRIMARY_KEY", primary_key_compat, after=new[field]))



    return changes

def required_bump(changes: list[Change]) -> Literal["major", "minor", "patch"]:
    """Nhận danh sách Change từ phép so hợp đồng.
    Trả major, minor hoặc patch tối thiểu theo thay đổi nghiêm trọng nhất.
    Danh sách rỗng có mức tối thiểu patch.
    Thêm 1 cột optional và sửa 1 mô tả yêu cầu minor, ví dụ 1.4.0 lên 1.5.0.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """

    if len(changes) == 0: return "patch"

    severity = {
        1: "major",
        2: "minor",
        3: "patch",
    }

    highest_severity = severity[3]

    for change in changes:
        if change.classification == "COMPATIBLE" and change.kind != "DESCRIPTION":
            highest_severity = severity[2]
        elif change.classification == "BREAKING":
            highest_severity = severity[1]
            break
        else:
            pass

    return highest_severity


def contract_gate(base: Contract, proposed: Contract, migration: Migration | None,
                  trusted_approvals: list[Approval], ownership: Ownership,
                  rows: list[dict[str, object]]) -> CiResult:
    """Nhận base, candidate, migration tùy chọn, registry phê duyệt tin cậy, ownership và các hàng fixture.
    Trả CiResult(decision, reason, fixture_check, changes). decision là PASS hoặc BLOCK.
    reason theo bảng "Thứ tự quyết định" trong docs/CONTRACT_RULES.md. Hai reason khi PASS là
    COMPATIBLE_CHANGE (không tăng major) và MIGRATION_VERIFIED (tăng major).
    fixture_check là SKIPPED khi chưa chạy fixture, PASS hoặc FAIL khi đã chạy.
    version(contract) trả bộ số (major, minor, patch). migration_matches và fixture_valid
    được cấp sẵn trong lib/contracts.py.
    Kiểm hình dạng và phiên bản trước khi kiểm phê duyệt, migration và fixture. Fixture rỗng không xác nhận migration.
    Đổi cột ở 1.5.0 bị BLOCK. Candidate 2.0.0 cần đủ phê duyệt khớp digest và fixture đạt.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    if (not valid_contract(base) or not valid_contract(proposed)
            or base.document["id"] != proposed.document["id"]):
        return CiResult("BLOCK", "INVALID_CONTRACT")


    #verify version
    changes = classify_changes(base, proposed)

    #0 - major, 1 - minor, 2 - patch
    #E.g. v1.4.0 -> (1, 4, 0)
    bump_required = required_bump(changes)
    base_bump = version(base)
    proposed_bump = version(proposed)

    if base_bump == proposed_bump:
        return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL")

    if bump_required == "major":
        if (proposed_bump[0] - base_bump[0] <= 0):
            return CiResult("BLOCK", "BREAKING_REQUIRES_MAJOR")
    elif (bump_required == "minor"):
        if (proposed_bump[1] - base_bump[1] <= 0) or (proposed_bump[0] - base_bump[0] <= 0):
            return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL")
    elif (bump_required == "patch"):
        if (proposed_bump[2] - base_bump[2] <= 0) or (proposed_bump[1] - base_bump[1] <= 0) or (proposed_bump[0] - base_bump[0] <= 0):
            return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL")

    approved_consumer = []
    #approval check
    for approval in trusted_approvals:
        if approval.to_version == proposed.document["version"] and approval.candidate_sha256 == proposed.sha256:
            approved_consumer.append(approval.consumer_id)

    decisive_consumer = ownership.required_consumers - set(approved_consumer)
    if decisive_consumer: return CiResult("BLOCK", "MISSING_CONSUMER_APPROVAL")

    #Migration match check
    if (proposed_bump[0] - base_bump[0] > 0):
        if not migration_matches(base, proposed, migration):
            return CiResult("BLOCK", "MIGRATION_MISMATCH")

        fixture_check = "PASS" if fixture_valid(proposed, rows, migration) else "FAIL"
        if fixture_check == "FAIL":
            return CiResult("BLOCK", "FIXTURE_FAILED", fixture_check)
        else: return CiResult("PASS", "MIGRATION_VERIFIED", fixture_check)
    else:
        fixture_check = fixture_valid(proposed, rows)
        if fixture_check == "FAIL":
            return CiResult("BLOCK", "FIXTURE_FAILED", fixture_check)
        else: return CiResult("PASS", "	COMPATIBLE_CHANGE", fixture_check)