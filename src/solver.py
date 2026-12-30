"""Backtracking search for admissible rosters. Runs in one process, parallel.py divides the work.

Author: Lukáš Knejzlík
"""

import random
from collections import Counter, deque
from itertools import combinations, dropwhile

from config import week_number
from describe import format_date

HEARTBEAT = 100
"""Number of placed teams between two heartbeats of the search."""

OBSTACLE_CHECKS = 200
"""Number of heartbeats after which the staffing of single days and pairs of days is not examined any more."""

UNWANTED_LOAD = 6
"""Extra load of a doctor in a slot against their preference, in shifts. Affects only the order of teams.

A higher number fulfils more wishes in the first rosters. From about 20 the work is divided so unevenly
that the search gets stuck when the maximums are tight.
"""


class Solver:
    """Depth-first search over staffed shifts in chronological order.

    A slot is one staffed shift on one day. Each slot gets a team, which is a tuple of doctors.
    Rules that concern a single slot are applied once, when the teams are prepared.
    Rules that connect several slots are checked during the search.
    placed is the number of teams tried so far. checks is the rest of OBSTACLE_CHECKS.
    """

    def __init__(self, config):
        """Prepare teams, limits and chains.

        :param config: validated Config
        """
        self.config = config
        self.slots = [(day, shift.name) for day in range(config.days) for shift in config.shifts
                      if (demand := config.demand_for(day, shift.name)) and demand.max > 0]
        prepared = {}
        self.teams = [self._prepare_teams(day, shift, prepared) for day, shift in self.slots]
        self.doctors = [{doctor for team in teams for doctor in team} for teams in self.teams]
        self.unwanted = [self._unwanted_doctors(day, shift) for day, shift in self.slots]
        self.roster = [()] * len(self.slots)
        self.checks = 0
        self.worked = Counter()
        self.placed = 0
        self.counts = []
        self.maximums = []
        self.limit_slots = []
        self.limit_minimums = []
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

    def _prepare_teams(self, day, shift, prepared):
        """List the teams that satisfy the demand and all rules of a single slot.

        The order is shuffled with a fixed seed. Equally loaded teams are then not tried in alphabetical order
        and every run gets the same tasks in the same order.

        :param prepared: dict of the teams already listed for a demand and its rules. Similar slots share the teams,
            which saves time and memory.
        """
        demand = self.config.demand_for(day, shift)
        rules = [rule for rule in self.config.rules if day in rule.days and shift in rule.shifts]
        key = id(demand), tuple(id(rule) for rule in rules)
        if key not in prepared:
            prepared[key] = self._list_teams(demand, rules)
        teams = list(prepared[key])
        random.Random(f"{day} {shift}").shuffle(teams)
        return teams

    def _list_teams(self, demand, rules):
        """List the teams that satisfy a demand and all rules that concern a single slot.

        :param rules: rules whose days and shifts include the slot
        """
        banned = {doctor for rule in rules if rule.type == "count" and rule.max == 0 for doctor in rule.doctors}
        holders = {doctor.name: doctor.qualifications for doctor in self.config.doctors}
        teams = []
        names = [name for name in holders if name not in banned]
        for size in range(demand.min, min(demand.max, len(names)) + 1):
            for team in combinations(names, size):
                qualified = all(sum(name in holders[doctor] for doctor in team) >= count
                                for name, count in demand.qualified.items())
                if qualified and all(self._team_respects(rule, team) for rule in rules):
                    teams.append(team)
        return teams

    def _unwanted_doctors(self, day, shift):
        """Return the set of doctors whose preference does not include the slot."""
        return {doctor for rule in self.config.rules if rule.type == "preference"
                and not (day in rule.days and shift in rule.shifts) for doctor in rule.doctors}

    @staticmethod
    def _team_respects(rule, team):
        """Check a not_together or only_with rule. Other rule types always pass."""
        listed = [doctor for doctor in team if doctor in rule.doctors]
        if rule.type == "not_together":
            return len(listed) < 2
        if rule.type == "only_with":
            return not listed or any(doctor in rule.partners for doctor in team)
        return True

    def _period(self, day, period):
        """Return the number of the day, week or whole period that contains a day."""
        return {"day": day, "week": week_number(self.config.start, day), "whole": 0}[period]

    def _split(self, slots, period):
        """Group slots by day, week or whole period. Returns a dict of period number to a list of slots."""
        groups = {}
        for slot in slots:
            groups.setdefault(self._period(self.slots[slot][0], period), []).append(slot)
        return groups

    def _add_limits(self, number, rule, doctor):
        """Create one counter for each day, week or whole period of a count rule.

        A minimum applies to every period with at least one selected day.
        It is converted to the count required right after each slot, given the slots that remain.

        :param number: rule number used in messages
        """
        periods = {}
        for day in sorted(rule.days):
            periods.setdefault(self._period(day, rule.period), []).extend(
                slot for slot, (slot_day, shift) in enumerate(self.slots)
                if slot_day == day and shift in rule.shifts and doctor in self.doctors[slot])
        for slots in periods.values():
            limit = len(self.counts)
            minimum = rule.min or 0
            self.counts.append(0)
            self.maximums.append(len(slots) if rule.max is None else rule.max)
            self.limit_slots.append(frozenset(slots))
            self.limit_minimums.append(minimum)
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

    def can_combine(self, doctor, groups):
        """Check whether the rules let a doctor work in one slot of every group.

        Only the rules of this doctor matter, other doctors are not placed. The roster is empty again afterwards.

        :param groups: list of lists of slots in chronological order
        """
        if not groups:
            return True
        for slot in groups[0]:
            if doctor in self.doctors[slot] and self._can_work(slot, doctor):
                self._place(slot, (doctor,), 1)
                possible = self.can_combine(doctor, groups[1:])
                self._place(slot, (), -1)
                if possible:
                    return True
        return False

    def _available_teams(self, slot):
        """Yield the teams whose members can all work in the slot, the least loaded team first.

        The load of a doctor is the number of their shifts so far, with shifts of the same type counted twice.
        Of equally loaded teams the smaller one is first, because every extra doctor uses up a part of their limits.
        Without this order the doctors at the front would use up their limits early
        and the search would get stuck near the end of the period.
        The last slot is not sorted, the order cannot matter there and most of the time is spent in it.
        """
        available = {doctor for doctor in self.doctors[slot] if self._can_work(slot, doctor)}
        teams = [team for team in self.teams[slot] if available.issuperset(team)]
        if slot < len(self.slots) - 1:
            shift = self.slots[slot][1]
            load = {doctor: self.worked[doctor] + self.worked[doctor, shift]
                    + (UNWANTED_LOAD if doctor in self.unwanted[slot] else 0) for doctor in available}
            teams.sort(key=lambda team: (sum(load[doctor] for doctor in team), len(team)))
        yield from teams

    def _place(self, slot, team, change):
        """Write a team to the roster and add change to the counters of its members.

        :param team: tuple of doctors, or the empty tuple when the slot is being cleared
        :param change: 1 when placing, -1 when clearing
        """
        for doctor in team or self.roster[slot]:
            self.worked[doctor] += change
            self.worked[doctor, self.slots[slot][1]] += change
            for limit in self.limits[slot][doctor]:
                self.counts[limit] += change
        self.roster[slot] = team

    def search(self, first=0, last=None, minimums=True, position=()):
        """Fill the slots from first up to last (exclusive) in every admissible way.

        Yields True when self.roster holds a new roster. The caller must copy it before continuing.
        Yields False as a heartbeat after every HEARTBEAT placed teams, so the caller can stop the search.
        An explicit stack of generators is used, because long periods would exceed the recursion limit.

        :param first: first slot to fill, earlier slots are taken as they are
        :param last: end of the filled range, None for all slots
        :param minimums: False skips the minimums of count rules, for a search in an isolated part
        :param position: value of position() saved at a heartbeat, the search continues from there
        """
        last = len(self.slots) if last is None else last
        if minimums and self.unreachable:
            return
        stack = [self._available_teams(first)]
        for slot, number in enumerate(position, first):
            if slot > first:
                self._place(slot - 1, next(stack[-1]), 1)
                stack.append(self._available_teams(slot))
            stack[-1] = dropwhile(self.teams[slot][number].__ne__, stack[-1])
        while stack:
            slot = first + len(stack) - 1
            if self.roster[slot]:
                self._place(slot, (), -1)
            team = next(stack[-1], None)
            if team is None:
                stack.pop()
                continue
            self._place(slot, team, 1)
            self.placed += 1
            if self.placed % HEARTBEAT == 0:
                yield False
            if minimums and any(self.counts[limit] < required for limit, required in self.minimums[slot]):
                continue
            if slot + 1 == last:
                yield True
            else:
                stack.append(self._available_teams(slot + 1))

    def position(self, first):
        """Describe where the search is at a heartbeat.

        The last team has just been placed and its slot has not been evaluated yet.
        A search that continues from here places the same team once more and evaluates it.
        The teams before it in every slot are skipped, everything that begins with them has been searched.

        :param first: first slot filled by the search
        :return: list of indexes to self.teams, one for each filled slot
        """
        return [self.teams[slot].index(self.roster[slot])
                for slot in range(first, len(self.slots)) if self.roster[slot]]

    def load(self, prefix):
        """Replace the roster with the teams of a prefix.

        Clears every slot first. Then writes the teams of the prefix to the first slots, in order.
        Updates self.roster and the counters of the doctors and the limits.

        :param prefix: sequence of teams, one team for each leading slot
        """
        for slot in range(len(self.slots)):
            self._place(slot, (), -1)
        for slot, team in enumerate(prefix):
            self._place(slot, team, 1)

    def split(self, target):
        """Divide the search into prefixes that can be searched separately.

        Starts from the empty prefix. Expands the first prefix by one slot, with every admissible team.
        Stops when there are target prefixes or when the prefixes cover all slots except the last one.
        Longer prefixes come from the teams that are tried first, so they are sorted to the front.
        The tasks are then in the same order as in a search without division.
        Changes self.roster and the counters, as load and search do.

        :param target: number of prefixes to aim for
        :return: list of tuples of teams, each tuple is a prefix of leading slots; may be shorter than target
        """
        prefixes = deque([()])
        while prefixes and len(prefixes) < target and len(prefixes[0]) < len(self.slots) - 1:
            slot = len(prefixes[0])
            self.load(prefixes.popleft())
            prefixes.extend(tuple(self.roster[:slot + 1]) for is_roster in self.search(slot, slot + 1) if is_roster)
        return sorted(prefixes, key=len, reverse=True)

    def as_dict(self):
        """Return a copy of the current roster as a dict of (day, shift name) to a team."""
        return dict(zip(self.slots, self.roster))

    def obstacles(self):
        """Find simple reasons why no roster can exist.

        Reports minimums that cannot be reached, minimums that contradict the maximums of the same doctor
        and a week or period with too few doctors for its shifts.
        Then days that cannot be staffed even on their own and, when there are none, pairs of neighbouring days.
        An empty list does not prove that a roster exists, see also OBSTACLE_CHECKS.

        :return: list of messages, empty when no such reason was found
        """
        found = (self.unreachable or self._contradictions()) + self._shortage()
        self.checks = OBSTACLE_CHECKS
        for width in (1, 2):
            for day in range(self.config.days - width + 1):
                window = [slot for slot, (slot_day, _) in enumerate(self.slots) if day <= slot_day < day + width]
                if window and not self._can_fill(window[0], window[-1] + 1):
                    dates = " and ".join(format_date(self.config, day + offset) for offset in range(width))
                    found.append(f"{dates}: the shifts cannot be staffed.")
            if found:
                break
        return found

    def _contradictions(self):
        """Compare every minimum of a doctor with the number of shifts allowed by their maximums.

        :return: list of messages
        """
        found = []
        for doctor in self.config.doctors:
            for limit in sorted(self._limits_in(doctor.name, range(len(self.slots)))):
                minimum = self.limit_minimums[limit]
                can = self._capacity(doctor.name, sorted(self.limit_slots[limit]), ("week", "day"))
                if minimum > can:
                    found.append(
                        f"{doctor.name} needs at least {minimum} shifts, but the other rules allow at most {can}.")
        return found

    def _shortage(self):
        """Compare the needed number of doctors with the number the doctors can cover.

        Checked for each week and the whole period, for all shifts and each shift type,
        for all doctors and the holders of each required qualification.

        :return: list with the first shortage found, or an empty list
        """
        demands = [self.config.demand_for(day, shift) for day, shift in self.slots]
        names = [shift.name for shift in self.config.shifts]
        doctors = self.config.doctors
        for period, inner in (("week", ("day",)), ("whole", ("week", "day"))):
            for number, group in self._split(range(len(self.slots)), period).items():
                where = f"week {number}" if period == "week" else "the whole period"
                for shifts in [names] + [[name] for name in names]:
                    slots = [slot for slot in group if self.slots[slot][1] in shifts]
                    need = sum(demands[slot].min for slot in slots)
                    most = sum(demands[slot].max for slot in slots)
                    can = sum(self._capacity(doctor.name, slots, inner) for doctor in doctors)
                    label = f"{where}, {' + '.join(shifts)}"
                    if can < need:
                        return [f"{label}: {need} places to fill, but the doctors can cover at most {can}."]
                    least = sum(max((self.limit_minimums[limit] for limit in self._limits_in(doctor.name, slots)
                                     if self.limit_slots[limit].issubset(slots)), default=0) for doctor in doctors)
                    if least > most:
                        return [f"{label}: {most} places to fill, but the minimums require at least {least}."]
                    for name in {name for slot in slots for name in demands[slot].qualified}:
                        places = [slot for slot in slots if name in demands[slot].qualified]
                        need = sum(demands[slot].qualified[name] for slot in places)
                        can = sum(self._capacity(doctor.name, places, inner)
                                  for doctor in doctors if name in doctor.qualifications)
                        if can < need:
                            return [f"{label}: {need} places for {name}, but its holders can cover at most {can}."]
        return []

    def _limits_in(self, doctor, slots):
        """Return the indexes of all limits of a doctor that touch the given slots."""
        return {limit for slot in slots for limit in self.limits[slot].get(doctor, ())}

    def _capacity(self, doctor, slots, inner):
        """Return an upper bound of the shifts a doctor can work in the given slots.

        Smaller periods are bounded first and added up. A limit then allows its maximum
        plus the slots that it does not cover.

        :param inner: names of the smaller periods, from the largest one
        """
        possible = [slot for slot in slots if doctor in self.doctors[slot]]
        capacity = len(possible)
        if inner:
            capacity = sum(self._capacity(doctor, part, inner[1:])
                           for part in self._split(possible, inner[0]).values())
        for limit in self._limits_in(doctor, possible):
            outside = sum(slot not in self.limit_slots[limit] for slot in possible)
            capacity = min(capacity, self.maximums[limit] + outside)
        return capacity

    def _can_fill(self, first, last):
        """Check whether an isolated range of slots has at least one solution. Leaves the roster empty.

        Every heartbeat uses up one of self.checks. When none is left, the answer is True, because nothing
        was disproved.
        """
        found = False
        for is_roster in self.search(first, last, minimums=False):
            self.checks -= not is_roster
            if is_roster or self.checks <= 0:
                found = True
                break
        for slot in range(first, last):
            self._place(slot, (), -1)
        return found
