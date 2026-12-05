"""The fixed list of plants shown at launch (AC-7): name, floor, and one initial watering each.

Used only by `store.py` when no data file exists yet, so a seeded plant never shows "never watered".
"""

from __future__ import annotations

SEEDED_PLANTS: list[dict] = [
    {"id": "monstera", "name": "Monstera", "floor": 1,
     "history": [{"date": "2026-11-20", "name": "Dana"}]},
    {"id": "snake-plant", "name": "Snake Plant", "floor": 1,
     "history": [{"date": "2026-11-18", "name": "Priya"}]},
    {"id": "pothos", "name": "Pothos", "floor": 1,
     "history": [{"date": "2026-11-25", "name": "Omar"}]},
    {"id": "peace-lily", "name": "Peace Lily", "floor": 1,
     "history": [{"date": "2026-11-15", "name": "Sam"}]},
    {"id": "zz-plant", "name": "ZZ Plant", "floor": 1,
     "history": [{"date": "2026-11-22", "name": "Dana"}]},
    {"id": "rubber-plant", "name": "Rubber Plant", "floor": 1,
     "history": [{"date": "2026-11-19", "name": "Priya"}]},
    {"id": "fiddle-leaf-fig", "name": "Fiddle Leaf Fig", "floor": 2,
     "history": [{"date": "2026-11-21", "name": "Omar"}]},
    {"id": "spider-plant", "name": "Spider Plant", "floor": 2,
     "history": [{"date": "2026-11-23", "name": "Sam"}]},
    {"id": "aloe-vera", "name": "Aloe Vera", "floor": 2,
     "history": [{"date": "2026-11-17", "name": "Dana"}]},
    {"id": "philodendron", "name": "Philodendron", "floor": 2,
     "history": [{"date": "2026-11-24", "name": "Priya"}]},
    {"id": "succulent-mix", "name": "Succulent Mix", "floor": 2,
     "history": [{"date": "2026-11-16", "name": "Omar"}]},
    {"id": "bamboo-palm", "name": "Bamboo Palm", "floor": 2,
     "history": [{"date": "2026-11-26", "name": "Sam"}]},
]
