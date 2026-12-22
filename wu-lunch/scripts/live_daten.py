"""Kennzeichen für Tests, die die veröffentlichten Menüdaten lesen.

Warum: Diese Daten ändern sich mit jedem Import. Vom 17. bis 22.12.2026 passte ein solcher Test nicht mehr zu den
Daten, der Testjob scheiterte, und deshalb lief fünf Tage lang kein WU-Import – der den Fehler sonst selbst
überschrieben hätte. Im Import-Workflow setzt der Testjob WU_TESTS_OHNE_LIVEDATEN=1: Tests des Programms sperren den
Import weiter, Tests der Daten laufen danach getrennt und melden sich nur. In Pull Requests laufen immer alle.
"""
import os
import unittest

braucht_live_daten = unittest.skipIf(os.environ.get("WU_TESTS_OHNE_LIVEDATEN") == "1",
                                     "Daten-Test: läuft im Import-Workflow getrennt und sperrt den Import nicht")
