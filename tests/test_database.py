"""
database.py のテスト
- 学年マッチングのピュア関数
- 子ども CRUD
"""

from datetime import date

import pytest

import database
from database import (
    _extract_grade_number,
    _grade_in_range,
    is_task_relevant_to_child,
    get_dismissal_time_for_child,
    add_child,
    get_children,
    delete_child,
    update_child_grade,
    get_all_children,
    save_print,
    save_tasks,
    find_duplicate_task,
    mark_task_registered,
    update_task_print_id,
    get_unregistered_tasks_for_print,
)


class TestExtractGradeNumber:
    def test_elementary(self):
        assert _extract_grade_number("3年") == 3

    def test_middle_school(self):
        assert _extract_grade_number("中学2年") == 2

    def test_high_school(self):
        assert _extract_grade_number("高校1年") == 1

    def test_short_prefix(self):
        assert _extract_grade_number("中1年") == 1

    def test_all_grades_returns_none(self):
        assert _extract_grade_number("全学年") is None


class TestGradeInRange:
    def test_lower_bound(self):
        assert _grade_in_range(1, "1〜4年") is True

    def test_upper_bound(self):
        assert _grade_in_range(4, "1〜4年") is True

    def test_mid_range(self):
        assert _grade_in_range(2, "1〜4年") is True

    def test_out_of_range_high(self):
        assert _grade_in_range(5, "1〜4年") is False

    def test_out_of_range_low(self):
        assert _grade_in_range(0, "1〜4年") is False

    def test_fullwidth_tilde(self):
        assert _grade_in_range(2, "1～4年") is True  # ～ (U+FF5E)

    def test_hyphen_separator(self):
        assert _grade_in_range(2, "1-4年") is True


class TestIsTaskRelevantToChild:
    def test_all_grades(self):
        task = {"target_grades": ["全学年"]}
        assert is_task_relevant_to_child(task, "3年") is True

    def test_matching_grade(self):
        task = {"target_grades": ["3年", "4年"]}
        assert is_task_relevant_to_child(task, "3年") is True

    def test_non_matching_grade(self):
        task = {"target_grades": ["3年", "4年"]}
        assert is_task_relevant_to_child(task, "5年") is False

    def test_range_match(self):
        task = {"target_grades": ["1〜4年"]}
        assert is_task_relevant_to_child(task, "2年") is True
        assert is_task_relevant_to_child(task, "5年") is False

    def test_middle_school_exact(self):
        task = {"target_grades": ["中学1年"]}
        assert is_task_relevant_to_child(task, "中学1年") is True
        assert is_task_relevant_to_child(task, "中学2年") is False

    def test_empty_targets_defaults_to_relevant(self):
        task = {"target_grades": []}
        assert is_task_relevant_to_child(task, "1年") is True


class TestGetDismissalTimeForChild:
    def test_range_match(self):
        task = {
            "dismissal_times": [
                {"grades": "1〜4年", "time": "13:00"},
                {"grades": "5年", "time": "13:30"},
            ]
        }
        assert get_dismissal_time_for_child(task, "2年") == "13:00"
        assert get_dismissal_time_for_child(task, "5年") == "13:30"

    def test_no_dismissal_times(self):
        task = {"dismissal_times": []}
        assert get_dismissal_time_for_child(task, "1年") is None

    def test_all_grades_keyword(self):
        task = {
            "dismissal_times": [
                {"grades": "全学年", "time": "14:00"},
            ]
        }
        assert get_dismissal_time_for_child(task, "3年") == "14:00"


class TestChildCRUD:
    def test_add_and_get(self, setup_db):
        add_child("user1", "たろう", "1年")
        children = get_children("user1")
        assert len(children) == 1
        assert children[0]["name"] == "たろう"
        assert children[0]["grade"] == "1年"

    def test_multiple_children(self, setup_db):
        add_child("user1", "たろう", "1年")
        add_child("user1", "はなこ", "中学2年")
        assert len(get_children("user1")) == 2

    def test_user_isolation(self, setup_db):
        add_child("user1", "たろう", "1年")
        add_child("user2", "はなこ", "2年")
        assert len(get_children("user1")) == 1
        assert len(get_children("user2")) == 1

    def test_update_grade(self, setup_db):
        child_id = add_child("user1", "たろう", "1年")
        update_child_grade(child_id, "2年")
        assert get_children("user1")[0]["grade"] == "2年"

    def test_delete_child(self, setup_db):
        child_id = add_child("user1", "たろう", "1年")
        delete_child(child_id)
        assert get_children("user1") == []

    def test_get_all_children_across_users(self, setup_db):
        add_child("user1", "たろう", "1年")
        add_child("user2", "はなこ", "2年")
        all_children = get_all_children()
        assert len(all_children) == 2
        user_ids = {c["user_id"] for c in all_children}
        assert user_ids == {"user1", "user2"}


class TestFindDuplicateTask:
    def test_no_duplicate(self, setup_db):
        result = find_duplicate_task("user1", "運動会", "2026-05-10")
        assert result is None

    def test_finds_duplicate(self, setup_db):
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
        ])
        result = find_duplicate_task("user1", "運動会", "2026-05-10")
        assert result is not None
        assert result["title"] == "運動会"

    def test_different_user_not_duplicate(self, setup_db):
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
        ])
        result = find_duplicate_task("user2", "運動会", "2026-05-10")
        assert result is None

    def test_different_date_not_duplicate(self, setup_db):
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
        ])
        result = find_duplicate_task("user1", "運動会", "2026-05-11")
        assert result is None

    def test_none_due_date_returns_none(self, setup_db):
        assert find_duplicate_task("user1", "運動会", None) is None

    @pytest.mark.parametrize("stored", ["2026-5-10", "2026/05/10", " 2026-05-10", "2026-05-10"])
    def test_matches_stored_noncanonical_date(self, setup_db, stored):
        """正規化前に保存された表記ゆれの行も、正規形の日付で重複として見つける"""
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": stored, "task_type": "event"},
        ])
        result = find_duplicate_task("user1", "運動会", "2026-05-10")
        assert result is not None
        assert result["due_date"] == stored

    def test_unreadable_dates_compared_as_is(self, setup_db):
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": "5月上旬", "task_type": "event"},
        ])
        assert find_duplicate_task("user1", "運動会", "5月上旬") is not None
        assert find_duplicate_task("user1", "運動会", "5月下旬") is None


class TestMarkTaskRegistered:
    def test_stores_calendar_event_id(self, setup_db):
        print_id = save_print("user1", "テスト", "テスト要約")
        task_ids = save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
        ])
        mark_task_registered(task_ids[0], "evt_abc123")
        dup = find_duplicate_task("user1", "運動会", "2026-05-10")
        assert dup["is_registered_to_calendar"] == 1
        assert dup["calendar_event_id"] == "evt_abc123"


class TestFindDuplicateTaskFields:
    """find_duplicate_task はカレンダー再登録に必要なフィールドを返す"""

    def test_returns_full_task_payload(self, setup_db):
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [{
            "title": "運動会",
            "description": "雨天順延",
            "due_date": "2026-05-10",
            "task_type": "event",
            "target_grades": ["1年", "2年"],
            "dismissal_times": [{"grades": "1〜2年", "time": "13:00"}],
        }])
        dup = find_duplicate_task("user1", "運動会", "2026-05-10")
        assert dup is not None
        assert dup["id"]
        assert dup["print_id"] == print_id
        assert dup["description"] == "雨天順延"
        assert dup["task_type"] == "event"
        assert dup["target_grades"] == ["1年", "2年"]
        assert dup["dismissal_times"] == [{"grades": "1〜2年", "time": "13:00"}]
        assert dup["is_registered_to_calendar"] == 0


class TestUpdateTaskPrintId:
    def test_repoints_task_to_new_print(self, setup_db):
        print_id_1 = save_print("user1", "1回目", "")
        print_id_2 = save_print("user1", "2回目", "")
        task_ids = save_tasks(print_id_1, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
        ])
        # 古いプリント側で取得できる
        before = get_unregistered_tasks_for_print(print_id_1, "user1")
        assert len(before) == 1
        # 付け替え
        update_task_print_id(task_ids[0], print_id_2)
        # 古いプリントには存在しなくなり、新しいプリント側で取得できる
        assert get_unregistered_tasks_for_print(print_id_1, "user1") == []
        after = get_unregistered_tasks_for_print(print_id_2, "user1")
        assert len(after) == 1
        assert after[0]["title"] == "運動会"


class TestGetAndDeleteTasksByIds:
    def _seed(self):
        print_id = save_print("user1", "テスト", "テスト要約")
        ids = save_tasks(print_id, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
            {"title": "遠足", "due_date": "2026-05-20", "task_type": "event"},
        ])
        other_print = save_print("user2", "テスト", "テスト要約")
        other_ids = save_tasks(other_print, "user2", [
            {"title": "参観日", "due_date": "2026-05-15", "task_type": "event"},
        ])
        return ids, other_ids

    def test_returns_only_own_tasks(self, setup_db):
        ids, other_ids = self._seed()
        tasks = database.get_tasks_by_ids("user1", ids + other_ids)
        assert [t["id"] for t in tasks] == ids
        assert "calendar_event_id" in tasks[0]

    def test_empty_ids(self, setup_db):
        assert database.get_tasks_by_ids("user1", []) == []
        assert database.delete_tasks("user1", []) == 0

    def test_delete_only_own_tasks(self, setup_db):
        ids, other_ids = self._seed()
        # 他人のタスク番号を混ぜても、自分のものしか消えない
        assert database.delete_tasks("user1", [ids[0]] + other_ids) == 1
        assert [t["id"] for t in database.get_all_tasks("user1")] == [ids[1]]
        assert [t["id"] for t in database.get_all_tasks("user2")] == other_ids


class TestIsCalendarEventShared:
    def test_shared_with_other_user(self, setup_db):
        p1 = save_print("user1", "テスト", "要約")
        [a] = save_tasks(p1, "user1", [{"title": "運動会", "due_date": "2026-05-10", "task_type": "event"}])
        p2 = save_print("user2", "テスト", "要約")
        [b] = save_tasks(p2, "user2", [{"title": "運動会", "due_date": "2026-05-10", "task_type": "event"}])
        mark_task_registered(a, "evt_shared")
        mark_task_registered(b, "evt_shared")
        assert database.is_calendar_event_shared("evt_shared", [a]) is True

    def test_not_shared_when_only_deleted_tasks_reference_it(self, setup_db):
        p1 = save_print("user1", "テスト", "要約")
        ids = save_tasks(p1, "user1", [
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
            {"title": "運動会", "due_date": "2026-05-10", "task_type": "event"},
        ])
        for task_id in ids:
            mark_task_registered(task_id, "evt_mine")
        assert database.is_calendar_event_shared("evt_mine", ids) is False

    def test_empty_event_id(self, setup_db):
        assert database.is_calendar_event_shared("", [1]) is False

    def test_empty_exclusion_counts_every_reference(self, setup_db):
        p1 = save_print("user1", "テスト", "要約")
        [a] = save_tasks(p1, "user1", [{"title": "運動会", "due_date": "2026-05-10", "task_type": "event"}])
        mark_task_registered(a, "evt")
        assert database.is_calendar_event_shared("evt", []) is True
        assert database.is_calendar_event_shared("evt_none", []) is False


class TestPurgeOldRecords:
    """前年度より前のタスク・プリントの削除"""

    CUTOFF = date(2026, 4, 1)

    def _print(self, created_at: str) -> int:
        pid = save_print("U1", "本文", "要約")
        with database.get_connection() as conn:
            conn.execute("UPDATE prints SET created_at = ? WHERE id = ?", (created_at, pid))
        return pid

    def _task(self, print_id: int, due_date, created_at: str = "2027-01-01 00:00:00") -> int:
        [tid] = save_tasks(print_id, "U1", [{"title": "t", "due_date": due_date}])
        with database.get_connection() as conn:
            conn.execute("UPDATE tasks SET created_at = ? WHERE id = ?", (created_at, tid))
        return tid

    def _task_ids(self) -> set[int]:
        with database.get_connection() as conn:
            return {r["id"] for r in conn.execute("SELECT id FROM tasks")}

    def _print_ids(self) -> set[int]:
        with database.get_connection() as conn:
            return {r["id"] for r in conn.execute("SELECT id FROM prints")}

    def test_deletes_tasks_due_before_cutoff(self, setup_db):
        pid = self._print("2027-01-01 00:00:00")
        old = self._task(pid, "2026-03-31")
        boundary = self._task(pid, "2026-04-01")
        assert database.purge_old_records(self.CUTOFF) == (1, 0)
        assert self._task_ids() == {boundary}
        assert old not in self._task_ids()

    def test_undated_task_judged_by_created_at_in_jst(self, setup_db):
        pid = self._print("2027-01-01 00:00:00")
        # UTC 2026-03-31 14:59 = JST 3/31 23:59 → 削除
        old = self._task(pid, None, created_at="2026-03-31 14:59:00")
        # UTC 2026-03-31 15:00 = JST 4/1 0:00 → 残す
        kept = self._task(pid, None, created_at="2026-03-31 15:00:00")
        database.purge_old_records(self.CUTOFF)
        assert self._task_ids() == {kept}
        assert old not in self._task_ids()

    def test_lenient_due_date_is_judged_by_its_date(self, setup_db):
        """表記ゆれのある due_date も年月日として読み、作成日が古くても未来の予定は残す"""
        pid = self._print("2027-01-01 00:00:00")
        old_created = "2025-04-01 00:00:00"
        spaced = self._task(pid, " 2027-05-01", created_at=old_created)
        unpadded = self._task(pid, "2027-5-1", created_at=old_created)
        slashed_old = self._task(pid, "2025/5/1")
        before = self._task(pid, "2026-03-31")
        boundary = self._task(pid, "2026-04-01", created_at=old_created)
        assert database.purge_old_records(self.CUTOFF) == (2, 0)
        assert self._task_ids() == {spaced, unpadded, boundary}
        assert {slashed_old, before}.isdisjoint(self._task_ids())

    def test_unreadable_due_date_is_judged_by_created_at(self, setup_db):
        """年月日として読めない due_date は予定日がわからないため、作成日で判定する"""
        pid = self._print("2027-01-01 00:00:00")
        self._task(pid, "不明", created_at="2025-06-01 00:00:00")
        recent = self._task(pid, "来年の5月", created_at="2026-06-01 00:00:00")
        assert database.purge_old_records(self.CUTOFF) == (1, 0)
        assert self._task_ids() == {recent}

    def test_deletes_old_print_only_when_no_tasks_remain(self, setup_db):
        emptied = self._print("2025-06-01 00:00:00")
        self._task(emptied, "2025-07-01")
        still_used = self._print("2025-06-01 00:00:00")
        self._task(still_used, "2026-05-01")
        recent = self._print("2026-04-01 00:00:00")
        assert database.purge_old_records(self.CUTOFF) == (1, 1)
        assert self._print_ids() == {still_used, recent}

    def test_idempotent(self, setup_db):
        pid = self._print("2025-06-01 00:00:00")
        self._task(pid, "2025-07-01")
        assert database.purge_old_records(self.CUTOFF) == (1, 1)
        assert database.purge_old_records(self.CUTOFF) == (0, 0)


class TestNormalizeStoredDueDates:
    """init_db で、正規化前に保存された due_date を正規形に揃える"""

    def _insert(self, due_date):
        with database.get_connection() as conn:
            conn.execute(
                "INSERT INTO tasks (print_id, user_id, title, due_date, task_type) VALUES (1, 'user1', ?, ?, 'event')",
                (f"予定{due_date!r}", due_date),
            )

    def _due_dates(self):
        with database.get_connection() as conn:
            return [r["due_date"] for r in conn.execute("SELECT due_date FROM tasks ORDER BY id")]

    def test_migrates_noncanonical_and_keeps_others(self, setup_db):
        for due in ["2026-5-10", "2026/05/10", " 2026-05-10", "2026-05-10", "5月上旬", None]:
            self._insert(due)
        database.init_db()
        assert self._due_dates() == ["2026-05-10", "2026-05-10", "2026-05-10", "2026-05-10", "5月上旬", None]
        # 2回目は何も変わらない
        with database.get_connection() as conn:
            assert database._normalize_stored_due_dates(conn) == 0

    def test_resent_old_task_is_reminded(self, setup_db):
        """旧形式で保存されていたタスクも、起動後は当日リマインドの対象になり、再送で重複しない"""
        # 基準日を固定する（翌日 2026-05-09 は月日が1桁なので旧形式との違いも分かりやすい）
        today = date(2026, 5, 8)
        d = date(2026, 5, 9)
        # 区切りを "/" にして、月日が2桁の日でも必ず正規形と違う文字列にする
        old_format = f"{d.year}/{d.month}/{d.day}"
        assert old_format != d.isoformat()
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [{"title": "運動会", "due_date": old_format, "task_type": "event"}])
        database.init_db()
        assert find_duplicate_task("user1", "運動会", d.isoformat()) is not None
        titles = [t["title"] for t in database.get_tasks_for_reminder(days_before=1, today=today)]
        assert titles == ["運動会"]


class TestReminderTargets:
    def test_task_notified_as_tomorrow_is_shown_again_today(self, setup_db):
        """前日に「明日の予定」として通知したタスクも、当日は「今日の予定」に出る"""
        print_id = save_print("user1", "テスト", "テスト要約")
        save_tasks(print_id, "user1", [{"title": "遠足", "due_date": "2026-12-02", "task_type": "event"}])

        tomorrow = database.get_tasks_for_reminder(days_before=1, today=date(2026, 12, 1))
        assert [t["title"] for t in tomorrow] == ["遠足"]
        database.mark_task_reminded(tomorrow[0]["id"])

        today = database.get_tasks_for_reminder(days_before=0, today=date(2026, 12, 2))
        assert [t["title"] for t in today] == ["遠足"]
