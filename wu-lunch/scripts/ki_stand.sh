#!/usr/bin/env bash
# Claude-Stapelstand (Batch-IDs, Antworten) und neue Kostenbuch-Zeilen über einen Neuaufsatz retten.
#
# Warum: Ein Lauf, der Anfragen in einen Claude-Stapel legt, MUSS die Stapel-ID behalten – sonst ist die
# Anfrage bezahlt, das Ergebnis aber unauffindbar und der nächste Lauf fragt erneut. Mehrere Workflows setzen
# ihren Arbeitsstand bei Push-Konflikten mit "git reset --hard" auf den neuesten master; davor sichern, danach
# zurückholen. Das Kostenbuch schreiben mehrere Workflows: Es werden nur die eigenen neuen Zeilen angehängt
# (.gitattributes: merge=union, damit gleichzeitige Anhänge sich nie widersprechen).
#
#   ki_stand.sh sichern  <ordner> <zustandsdatei>...
#   ki_stand.sh zurueck  <ordner>
#   ki_stand.sh veroeffentlichen <zweig> <nachricht> <zustandsdatei>...
#       nur Zustand + Kostenbuch committen und pushen – für Läufe, deren eigentliche Veröffentlichung
#       ausfiel (z. B. blockierte Freigabe), damit abgeschickte Stapel nicht verloren gehen.
set -euo pipefail

LEDGER="wu-lunch/data/metrics/api_kosten.csv"
HEADER="zeit,workflow,schritt,lokal,modell,batch,input_tokens,output_tokens,cache_read,cache_creation,usd_geschaetzt"

new_ledger_lines() {
  [[ -f "$LEDGER" ]] || return 0
  if git ls-files --error-unmatch "$LEDGER" >/dev/null 2>&1; then
    git diff --no-color -U0 HEAD -- "$LEDGER" | grep '^+[^+]' | cut -c2- || true
  else
    tail -n +2 "$LEDGER"
  fi
}

case "${1:-}" in
  sichern)
    dir="${2:?Ordner fehlt}"; shift 2
    rm -rf "$dir"; mkdir -p "$dir/dateien"
    for file in "$@"; do
      if [[ -f "$file" ]]; then mkdir -p "$dir/dateien/$(dirname "$file")"; cp "$file" "$dir/dateien/$file"; fi
    done
    new_ledger_lines > "$dir/kosten_neu.csv"
    ;;
  zurueck)
    dir="${2:?Ordner fehlt}"
    if [[ -d "$dir/dateien" ]]; then cp -r "$dir/dateien/." .; fi
    if [[ -s "$dir/kosten_neu.csv" ]]; then
      mkdir -p "$(dirname "$LEDGER")"
      [[ -s "$LEDGER" ]] || echo "$HEADER" > "$LEDGER"
      cat "$dir/kosten_neu.csv" >> "$LEDGER"
    fi
    ;;
  veroeffentlichen)
    # In einem eigenen Arbeitsbaum auf dem neuesten Stand: Der Arbeitsstand des Laufs bleibt unberührt
    # (Störungsmeldung und Fehlersuche sehen ihn weiterhin).
    branch="${2:?Zweig fehlt}"; message="${3:?Nachricht fehlt}"; shift 3
    script="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
    saved="$(mktemp -d)"; tree="$(mktemp -d)/baum"
    "$script" sichern "$saved" "$@"
    git fetch -q origin "$branch"
    git worktree add -q --detach "$tree" "origin/$branch"
    trap 'git worktree remove --force "$tree" >/dev/null 2>&1 || true' EXIT
    cd "$tree"
    "$script" zurueck "$saved"
    for file in "$@" "$LEDGER"; do if [[ -f "$file" ]]; then git add "$file"; fi; done
    if git diff --cached --quiet; then echo "Stapelstand unverändert"; exit 0; fi
    git commit -q -m "$message"
    for attempt in 1 2 3 4 5; do
      if git push -q origin HEAD:"$branch"; then exit 0; fi
      git fetch -q origin "$branch"
      git rebase -q "origin/$branch" || { git rebase --abort || true; echo "::warning::Stapelstand: Konflikt"; exit 1; }
    done
    echo "::warning::Stapelstand konnte nicht veröffentlicht werden"
    exit 1
    ;;
  *)
    echo "Aufruf: ki_stand.sh sichern|zurueck|veroeffentlichen ..." >&2
    exit 2
    ;;
esac
