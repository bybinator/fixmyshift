"""
Employee classification helper.

Loads roles.json and answers:
  - is this employee active?
  - which house (FOH / BOH) do they belong to?
  - what is their role?

Also reports anyone who worked during the period but isn't in the config,
so we can catch new hires we haven't classified yet.
"""
import json
from pathlib import Path
from dataclasses import dataclass


@dataclass
class Classification:
    house: str      # "FOH", "BOH", or "Unclassified"
    role: str       # "Server", "Busser", "Kitchen", or "Unknown"
    active: bool


_DEFAULT_WAGE_RATES = {
    "FOH": 18.04,
    "BOH": 18.04,
    "Manager": 18.04,
    "Unclassified": 18.04,
}


class Classifier:
    def __init__(self, config_path: str | Path = "roles.json"):
        config_path = Path(__file__).parent / config_path
        with open(config_path) as f:
            data = json.load(f)
        # lower-case keys for case-insensitive matching
        self._inactive = {n.lower() for n in data.get("inactive", [])}
        self._classifications = {
            name.lower(): info
            for name, info in data.get("classifications", {}).items()
        }
        self.wage_rates = {**_DEFAULT_WAGE_RATES, **data.get("wage_rates", {})}

    def classify(self, first_name: str, last_name: str = "") -> Classification:
        full = f"{first_name.strip()} {last_name.strip()}".strip().lower()
        if full in self._inactive or first_name.strip().lower() in self._inactive:
            return Classification("Inactive", "Inactive", active=False)
        info = self._classifications.get(full)
        if info is None:
            # try first-name-only match as a fallback
            info = self._classifications.get(first_name.strip().lower())
        if info is None:
            return Classification("Unclassified", "Unknown", active=True)
        return Classification(info["house"], info["role"], active=True)

    def wage_for(self, classification: Classification) -> float:
        """Pick the right hourly rate: Manager rate beats house rate."""
        if classification.role == "Manager":
            return self.wage_rates.get("Manager", _DEFAULT_WAGE_RATES["Manager"])
        return self.wage_rates.get(classification.house, _DEFAULT_WAGE_RATES["Unclassified"])


if __name__ == "__main__":
    c = Classifier()
    tests = [
        ("Maximiliano", ""),
        ("Jose", "isacc"),
        ("Andrew", ""),
        ("Ale", ""),
        ("uriel", "na"),
        ("Uriel", ""),
        ("Laura", ""),
        ("Somebody", "New"),
    ]
    for first, last in tests:
        r = c.classify(first, last)
        print(f"  {first} {last}  -> house={r.house}, role={r.role}, active={r.active}")
