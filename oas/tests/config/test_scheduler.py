"""Due tasks must survive the fixed-order scheduler, including newly registered tasks."""
from dataclasses import dataclass
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from module.config.config_manual import ConfigManual
from module.config.scheduler import TaskScheduler
from tasks.Script.config_optimization import ScheduleRule


@dataclass(frozen=True)
class Task:
    command: str
    next_run: datetime = datetime(2026,1,1)
    priority: int = 5


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        TaskScheduler.filter.load(ConfigManual.SCHEDULER_PRIORITY)
        if hasattr(TaskScheduler,'_warned_missing'):
            TaskScheduler._warned_missing.clear()

    def names(self,tasks,rule=ScheduleRule.FILTER):
        return [task.command for task in TaskScheduler.schedule(rule,tasks)]

    def test_due_soul_enhance_is_not_silently_discarded(self):
        self.assertEqual(self.names([Task('SoulEnhance')]),['SoulEnhance'])

    def test_soul_enhance_has_a_defined_place_after_soul_battles(self):
        tasks=[Task('TalismanPass'),Task('SoulEnhance'),Task('Orochi'),Task('Restart')]
        self.assertEqual(self.names(tasks),['Restart','Orochi','SoulEnhance','TalismanPass'])

    def test_new_task_absent_from_priority_table_still_runs(self):
        self.assertEqual(self.names([Task('FutureTask')]),['FutureTask'])

    def test_unlisted_tasks_follow_known_tasks_in_their_original_order(self):
        tasks=[Task('FutureB'),Task('TalismanPass'),Task('FutureA'),Task('Restart')]
        self.assertEqual(self.names(tasks),['Restart','TalismanPass','FutureB','FutureA'])

    def test_existing_fixed_order_is_unchanged(self):
        self.assertEqual(self.names([Task('TalismanPass'),Task('KekkaiUtilize'),Task('Restart'),Task('Orochi')]),
                         ['Restart','KekkaiUtilize','Orochi','TalismanPass'])

    def test_fifo_keeps_restart_first_and_orders_other_tasks_by_time(self):
        tasks=[Task('Later',datetime(2026,1,3)),Task('Restart',datetime(2026,1,4)),Task('Earlier',datetime(2026,1,1))]
        self.assertEqual(self.names(tasks,ScheduleRule.FIFO),['Restart','Earlier','Later'])

    def test_priority_mode_keeps_priority_and_time_order(self):
        tasks=[Task('Late',datetime(2026,1,3),5),Task('LowNumber',datetime(2026,1,4),2),Task('Early',datetime(2026,1,1),5)]
        self.assertEqual(self.names(tasks,ScheduleRule.PRIORITY),['LowNumber','Early','Late'])

    def test_scheduler_keeps_objects_and_does_not_mutate_the_input(self):
        tasks=[Task('SoulEnhance'),Task('Restart')]
        original=list(tasks)
        result=TaskScheduler.schedule(ScheduleRule.FILTER,tasks)
        self.assertEqual(tasks,original)
        self.assertEqual({id(task) for task in result},{id(task) for task in tasks})

    def test_empty_queue_stays_empty(self):
        for rule in ScheduleRule:
            with self.subTest(rule=rule):self.assertEqual(self.names([],rule),[])

    def test_missing_priority_is_reported_once_without_losing_the_task(self):
        with patch('module.config.scheduler.logger') as logger:
            self.names([Task('FutureTask')]);self.names([Task('FutureTask')])
        self.assertEqual(logger.warning.call_count,1)


if __name__=='__main__':
    unittest.main()
