"""Backtracking search for admissible rosters in a single process."""

import random
from itertools import combinations

from config import week_number
from describe import format_date

HEARTBEAT = 1000
"""Number of placed teams between two heartbeats of the search."""


class Solver:
    """Depth-first search over staffed shifts in chronological order.

    A slot is one staffed shift on one day. Each slot gets a team, which is a tuple of doctors.
    Rules that concern a single slot are applied once, when the teams are prepared.
    Rules that connect several slots are checked during the search.
    """

    def __init__(self, config):
        """Prepare teams, limits and chains.

        :param config: validated Config
        """
        self.config = config
        self.slots = [(day, shift.name) for day in range(config.days) for shift in config.shifts
                      if (demand := config.demand_for(day, shift.name)) and demand.doctors > 0]
        self.teams = [self._prepare_teams(day, shift) for day, shift in self.slots]
        self.doctors = [{doctor for team in teams for doctor in team} for teams in self.teams]
        self.roster = [()] * len(self.slots)
        self.counts = []
        self.maximums = []
        self.unreachable = []
        self.limits = [{doctor: [] for doctor in doctors} for doctors in self.doctors]
        self.chains = [{doctor: [] for doctor in doctors} for doctors in self.doctors]
        self.minimums = [[] for _ in self.slots]
        for number, rule in enumerate(config.rules, 1):
            for doctor in rule.doctors:
                if rule.type == "count" and rule.max != 0:
                    self._add_limits(number, rule, doctor)
                elif rule.type in ("consecutive", "succession"):
                    self._add_chains(rule, doctor)

    def _prepare_teams(self, day, shift):
        """List the teams that satisfy the demand and all rules of a single slot.

        The order is shuffled with a fixed seed, so that work spreads among doctors and every run is identical.
        Teams with fewer doctors working against their preference come first.
        Matching a preference is not rewarded, otherwise the doctor would get every preferred shift.
        """
        demand = self.config.demand_for(day, shift)
        rules = [rule for rule in self.config.rules if day in rule.days and shift in rule.shifts]
        banned = {doctor for rule in rules if rule.type == "count" and rule.max == 0 for doctor in rule.doctors}
        holders = {doctor.name: doctor.qualifications for doctor in self.config.doctors}
        teams = []
        for team in combinations([name for name in holders if name not in banned], demand.doctors):
            qualified = all(sum(name in holders[doctor] for doctor in team) >= count
                            for name, count in demand.qualified.items())
            if qualified and all(self._team_respects(rule, team) for rule in rules):
                teams.append(team)
        random.Random(f"{day} {shift}").shuffle(teams)
        wishes = [rule for rule in self.config.rules if rule.type == "preference" and rule not in rules]
        teams.sort(key=lambda team: sum(doctor in rule.doctors for rule in wishes for doctor in team))
        return teams

    @staticmethod
    def _team_respects(rule, team):
        """Check a not_together or only_with rule. Other rule types always pass."""
        listed = [doctor for doctor in team if doctor in rule.doctors]
        if rule.type == "not_together":
            return len(listed) < 2
        if rule.type == "only_with":
            return not listed or any(doctor in rule.partners for doctor in team)
        return True

    def _add_limits(self, number, rule, doctor):
        """Create one counter for each day, week or whole period of a count rule.

        A minimum applies to every period with at least one selected day.
        It is converted to the count required right after each slot, given the slots that remain.

        :param number: rule number used in messages
        """
        periods = {}
        for day in sorted(rule.days):
            key = {"day": day, "week": week_number(self.config.start, day), "whole": 0}[rule.period]
            periods.setdefault(key, []).extend(
                slot for slot, (slot_day, shift) in enumerate(self.slots)
                if slot_day == day and shift in rule.shifts and doctor in self.doctors[slot])
        for slots in periods.values():
            limit = len(self.counts)
            minimum = rule.min or 0
            self.counts.append(0)
            self.maximums.append(len(slots) if rule.max is None else rule.max)
            if minimum > len(slots):
                self.unreachable.append(
                    f"rule {number}: {doctor} needs {minimum} shifts, but only {len(slots)} are possible.")
            for position, slot in enumerate(slots, 1):
                self.limits[slot][doctor].append(limit)
                required = minimum - (len(slots) - position)
                if required > 0:
                    self.minimums[slot].append((limit, required))

    def _add_chains(self, rule, doctor):
        """Describe which earlier slots block a doctor from a slot.

        A chain is a list of groups of slots. The doctor is blocked when they work in every group.
        Succession has one group, the first shift on the previous day.
        Consecutive with maximum N has N groups, one for each of the N previous days.
        """
        if rule.type == "succession":
            targets, sources, length = (rule.next_shift,), (rule.first,), 1
        else:
            targets, sources, length = rule.shifts, rule.shifts, rule.max
        for slot, (day, shift) in enumerate(self.slots):
            if shift in targets and doctor in self.doctors[slot]:
                chain = [[other for other in range(slot) if self.slots[other][0] == day - back
                          and self.slots[other][1] in sources and doctor in self.doctors[other]]
                         for back in range(1, length + 1)]
                if all(chain):
                    self.chains[slot][doctor].append(chain)

    def _can_work(self, slot, doctor):
        """Check the maximums and chains of one doctor against the slots placed so far."""
        for limit in self.limits[slot][doctor]:
            if self.counts[limit] >= self.maximums[limit]:
                return False
        for chain in self.chains[slot][doctor]:
            if all(any(doctor in self.roster[other] for other in group) for group in chain):
                return False
        return True

    def _available_teams(self, slot):
        """Yield the teams whose members can all work in the slot."""
        available = {doctor for doctor in self.doctors[slot] if self._can_work(slot, doctor)}
        for team in self.teams[slot]:
            if available.issuperset(team):
                yield team

    def _place(self, slot, team, change):
        """Write a team to the roster and add change to the counters of its members.

        :param team: tuple of doctors, or the empty tuple when the slot is being cleared
        :param change: 1 when placing, -1 when clearing
        """
        for doctor in team or self.roster[slot]:
            for limit in self.limits[slot][doctor]:
                self.counts[limit] += change
        self.roster[slot] = team

    def search(self, first=0, last=None, minimums=True):
        """Fill the slots from first up to last (exclusive) in every admissible way.

        Yields True when self.roster holds a new roster. The caller must copy it before continuing.
        Yields False as a heartbeat after every HEARTBEAT placed teams, so the caller can stop the search.
        An explicit stack of generators is used, because long periods would exceed the recursion limit.

        :param first: first slot to fill, earlier slots are taken as they are
        :param last: end of the filled range, None for all slots
        :param minimums: False skips the minimums of count rules, for a search in an isolated part
        """
        last = len(self.slots) if last is None else last
        if minimums and self.unreachable:
            return
        placed = 0
        stack = [self._available_teams(first)]
        while stack:
            slot = first + len(stack) - 1
            if self.roster[slot]:
                self._place(slot, (), -1)
            team = next(stack[-1], None)
            if team is None:
                stack.pop()
                continue
            self._place(slot, team, 1)
            placed += 1
            if placed % HEARTBEAT == 0:
                yield False
            if minimums and any(self.counts[limit] < required for limit, required in self.minimums[slot]):
                continue
            if slot + 1 == last:
                yield True
            else:
                stack.append(self._available_teams(slot + 1))

    def as_dict(self):
        """Return a copy of the current roster as a dict of (day, shift name) to a team."""
        return dict(zip(self.slots, self.roster))

    def obstacles(self):
        """Find simple reasons why no roster can exist.

        Reports minimums that cannot be reached, days that cannot be staffed even on their own
        and, when there are none, pairs of neighbouring days that cannot be staffed.

        :return: list of messages, empty when no such reason was found
        """
        found = list(self.unreachable)
        for width in (1, 2):
            for day in range(self.config.days - width + 1):
                window = [slot for slot, (slot_day, _) in enumerate(self.slots) if day <= slot_day < day + width]
                if window and not self._can_fill(window[0], window[-1] + 1):
                    dates = " and ".join(format_date(self.config, day + offset) for offset in range(width))
                    found.append(f"{dates}: the shifts cannot be staffed.")
            if found:
                break
        return found

    def _can_fill(self, first, last):
        """Check whether an isolated range of slots has at least one solution. Leaves the roster empty."""
        found = any(self.search(first, last, minimums=False))
        for slot in range(first, last):
            self._place(slot, (), -1)
        return found
