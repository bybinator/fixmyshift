"""Find out what role/department data exists for classifying BOH vs FOH."""
import os
import json
from collections import Counter
from dotenv import load_dotenv

load_dotenv()

from homebase_client import HomebaseClient
from pay_period import current_period

client = HomebaseClient()
p = current_period()

print("=" * 60)
print("EMPLOYEES — what role info is attached?")
print("=" * 60)
employees = client.list_employees()
print(f"Total: {len(employees)}\n")

# Print the full first employee to see schema
print("Sample employee (first one):")
print(json.dumps(employees[0], indent=2, default=str)[:1500])
print()

# Count distinct values
role_counter = Counter()
dept_counter = Counter()
job_role_counter = Counter()
for e in employees:
    role_counter[e.get("role")] += 1
    dept_counter[e.get("department")] += 1
    job = e.get("job") or {}
    job_role_counter[job.get("default_role")] += 1
    for r in (job.get("roles") or []):
        job_role_counter[f"(roles list) {r}"] += 1

print("Distinct employee.role values:", dict(role_counter))
print("Distinct employee.department values:", dict(dept_counter))
print("Distinct employee.job.default_role / job.roles values:", dict(job_role_counter))

print()
print("=" * 60)
print("TIMECARDS — what role info is attached?")
print("=" * 60)
tcs = client.list_timecards(p.start, p.end)
tc_role = Counter()
tc_dept = Counter()
for tc in tcs:
    tc_role[tc.get("role")] += 1
    tc_dept[tc.get("department")] += 1
print(f"Total timecards: {len(tcs)}")
print("Distinct timecard.role values:", dict(tc_role))
print("Distinct timecard.department values:", dict(tc_dept))

# Dump names grouped by whatever signal IS populated
print()
print("Employee names + their job info:")
for e in sorted(employees, key=lambda x: (x.get("first_name") or "").lower()):
    job = e.get("job") or {}
    print(f"  {e.get('first_name','?')} {e.get('last_name','') or '':20s}"
          f"  role={e.get('role')!r:20s}  dept={e.get('department')!r:20s}"
          f"  job.default_role={job.get('default_role')!r}  job.roles={job.get('roles')}")
