"""Jedna blokada na ciężkie zapisy do SQLite (pobieranie z API, przeliczanie list, poranny cykl).

SQLite przyjmuje jeden zapis naraz; pobieranie dużego konta trzyma bazę minutami, więc równoległe
przeliczenie kończyło się „database is locked". Zamiast czekać w ciemno — od razu jasny komunikat.
"""
import threading

heavy_lock = threading.Lock()
BUSY_MSG = "Trwa pobieranie lub przeliczanie danych — spróbuj ponownie za kilka minut (duże konto: do ~10 min)."
