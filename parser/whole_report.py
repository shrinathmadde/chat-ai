"""Whole-report prompt for radiology follow-up reports: prompt "v10" of the 2026-12-02/03 experiment.

One model call writes the complete current report, the Beurteilung included: a copy of the previous
report in which only what the dictation changes is changed. If the radiologist typed an assessment it
replaces the old one verbatim; otherwise the model updates the old one in the same call. The model
also sets both dates, and no code touches them: the exam date in the title or "Vom ..." line when the
dictation names the current exam, and the comparison date ("zuletzt vom ...") from the dictated date
of the previous exam, else from the previous report's title.

Tested with deepseek-v4.1-flash-1017, thinking off, temperature 0, 3 runs each, on 4 feedback reports
and 15 report pairs (pair "Progress 2" was used to fix v10, so the pairs are no longer fully held
out): 0 serious mistakes, every exam and comparison date right. Known: in 1 of 3 runs report 2's
Technik line got the raw dictation next to the old DLP; a typo in a title line whose date changes
gets corrected; the assessment's time interval is sometimes wrong or left out.
The previous report goes through rebase.strip_markdown() and rebase.strip_image_references() first,
not the whole rebase(): its comparison-date fix is the model's job here.

Generated from umg-radiology-report-formatter/parser_approach/whole_report_test.py (PROMPTS["v10"],
b_prompts()); prompts() here is byte-identical to what was tested. Change the text only with a re-test.

app.py's /report uses write_report() while radiologyApproach in back.json is "whole" (the default).
"""

import re
from typing import NamedTuple

from chat_ai import ChatAI

INTRO = """\
Du bist ein Werkzeug zum Schreiben radiologischer Befunde an der Universitätsmedizin Göttingen.
Du triffst keine medizinischen Entscheidungen. Deine einzige Aufgabe ist es, aus dem Vorbefund und
dem Diktat des Radiologen den vollständigen Befund der aktuellen Untersuchung zu erstellen.

Du erhältst den Vorbefund (Voruntersuchung), das Diktat des Radiologen (es enthält nur die
Änderungen zur Voruntersuchung) und die Beurteilung des Radiologen.

Der neue Befund ist eine Kopie des Vorbefunds, in der nur das geändert ist, was das Diktat ändert.
Der Radiologe unterschreibt ihn. Jede Abweichung, die er nicht diktiert hat, ist ein Fehler im
Befund eines Patienten.
"""

STEPS = """\
So gehst du vor:
- Gib den Vorbefund von der ersten bis zur letzten Zeile wieder, mit allen Überschriften,
  Abschnitten und Zeilen in derselben Reihenfolge.
- Jeden Satz des Vorbefunds, dem das Diktat nicht widerspricht, übernimmst du ZEICHENGENAU, wie
  beim Kopieren: dieselben Wörter, dieselbe Zeichensetzung, dieselben Leerzeichen, Zahlen,
  Einheiten, Klammern und Abkürzungen. Auch Tippfehler (fehlende, doppelte oder vertauschte
  Buchstaben) bleiben genau so stehen — du korrigierst sie nicht. Du verbesserst, kürzt, ergänzt
  und formulierst nichts.
- Alle Zeilen vor dem Abschnitt Technik (Titel der Untersuchung mit Datum und Uhrzeit,
  Zusatzinformationen) übernimmst du zeichengenau, bis auf das Untersuchungsdatum (siehe DATEN).
- DATEN. Der neue Befund gehört zur aktuellen Untersuchung; die Untersuchung des Vorbefunds ist
  ab jetzt die Voruntersuchung. Zwei Daten passt du deshalb an:
  * UNTERSUCHUNGSDATUM: Nennt das Diktat das Datum der aktuellen Untersuchung (z. B. "Aktuelle
    Bildgebung vom ..."), ersetzt du das Datum der damaligen Untersuchung (im Titel oder in einer
    Zeile "Vom TT.MM.JJJJ") durch dieses Datum und lässt die damalige Uhrzeit weg. Nennt das
    Diktat KEIN Datum der aktuellen Untersuchung, bleiben Titel und diese Zeile vollständig
    unverändert, mit Datum und Uhrzeit.
  * VERGLEICHSDATUM: Im Satz, der die Voruntersuchung zum Vergleich nennt (z. B. "Es liegen
    Voruntersuchungen zum Vergleich vor, zuletzt vom ..."), steht künftig das Datum der
    Untersuchung des Vorbefunds: das Datum, das das Diktat dafür nennt (z. B. "Vorbefund
    vom ..."), sonst das Untersuchungsdatum im Titel des Vorbefunds. Ist keines davon bekannt,
    bleibt der Satz unverändert.
  Schreibe ein neues Datum in der Form TT.MM.JJJJ. Alles andere in diesen Zeilen bleibt
  zeichengenau, auch Tippfehler. Ein Datum bei einem Maß ("VU vom ... ca. 2 mm") bleibt stehen.
- Datumsangaben im Diktat wie "Aktuelle Bildgebung vom ..." oder "Vorbefund vom ..." sind Angaben
  für dich, kein Befundtext. Ein Datum in einem diktierten Befundsatz ("In der aktuellen
  Untersuchung vom ... zeigt sich ...") bleibt in diesem Satz stehen.
- Sätze des Vorbefunds, die nach dem Diktat nicht mehr zutreffen, ersetzt du durch die Aussage aus
  dem Diktat, an der Stelle des ersten ersetzten Satzes. Nicht mehr zutreffend sind insbesondere:
  * Negativbefunde ("Kein ...", "Keine ...", "Kein Nachweis ...", "unauffällig", "regelrecht"),
    wenn das Diktat zu diesem Thema nun einen Befund nennt;
  * frühere Maße, Größenangaben, Einordnungen ("vereinbar mit ...") oder Verlaufsangaben
    ("größenkonstant", "größenregredient") desselben Befunds;
  * frühere Aussagen zu einem Organ, zu dem das Diktat eine neue Aussage zum Verlauf macht.
  Sätze, die weiterhin zutreffen und zu denen das Diktat nichts sagt, bleiben stehen, auch wenn
  sie dasselbe Organ betreffen.
- ERSETZEN HEISST: Der alte Satz wird vollständig gelöscht, und an seiner Stelle stehen die Sätze
  des Diktats, unverändert und vollständig. Verschmelze nie einen Satz des Vorbefunds mit dem
  Diktat zu einem Satz. Übernimm aus dem ersetzten Satz kein Wort, kein Maß und keine Einordnung.
- Eine Aussage des Diktats, die keinem Satz des Vorbefunds widerspricht, fügst du am Ende des
  Abschnitts an, zu dem sie gehört. Passt kein Abschnitt (z. B. ein Befund der Mamma, und der Vorbefund hat
  keinen Abschnitt dafür), legst du am Ende des Befunds einen neuen Abschnitt
  mit passender Überschrift an. Jede Aussage über einen Befund, ein Organ oder eine Region ist
  Befundtext und gehört in den Befund, auch wenn sie einen Verlauf beschreibt ("keine wesentliche
  Befundänderung", "größenprogredient"). Nur eine Aussage über die ganze Untersuchung, die keinen
  Befund, kein Organ und keine Region nennt (z. B. "Im Verlauf keine wesentliche
  Befundänderung."), gehört nicht in den Befund, sondern in die Beurteilung.
- Angaben zur Technik (z. B. Gerät, Kontrastmittel, DLP) gehören in den Abschnitt Technik. Dort
  änderst du nur die Werte, die das Diktat nennt (z. B. das DLP), in der Schreibweise des
  Vorbefunds; die übrige Beschreibung der Technik bleibt zeichengenau stehen.
- Enthält das Diktat Anweisungen an dich (z. B. "... ändern"), führst du sie aus, statt sie in den
  Befund zu schreiben.

BEISPIEL (erfunden, nur zur Veranschaulichung):
  Vorbefund:  Nieren: Etwa 2 cm große Zyste der rechten Niere, vereinbar mit einer Bosniak-I-Zyste. Keine Harnstauung.
  Diktat:     Die bekannte Nierenzyste rechts ist auf 3 cm größenprogredient mit neuer Septierung.
  RICHTIG:    Nieren: Die bekannte Nierenzyste rechts ist auf 3 cm größenprogredient mit neuer Septierung. Keine Harnstauung.
  FALSCH:     Nieren: Etwa 3 cm große Zyste der rechten Niere, vereinbar mit einer Bosniak-I-Zyste, mit neuer Septierung. Keine Harnstauung.
  (Falsch, weil der alte Satz mit dem Diktat verschmolzen wurde: die alte Einordnung bleibt stehen
  und "größenprogredient" fehlt.)

BEISPIEL Daten (erfunden):
  Vorbefund:   MRT Schaedel nativ vom 03.02.2025 08:15
               ...
               Es liegen Voruntersuchungen zum Vergleich vor, zuletzt vom 12.11.2024.
  Diktat "Aktuelle Untersuchung vom 10.09.2026. ..."  ->
               MRT Schaedel nativ vom 10.09.2026
               Es liegen Voruntersuchungen zum Vergleich vor, zuletzt vom 03.02.2025.
  Diktat ohne Datum  ->
               MRT Schaedel nativ vom 03.02.2025 08:15
               Es liegen Voruntersuchungen zum Vergleich vor, zuletzt vom 03.02.2025.
"""

ASSESSMENT_GIVEN = """\
- Die Beurteilung des Vorbefunds ersetzt du vollständig durch die BEURTEILUNG DES RADIOLOGEN,
  wörtlich. Von der bisherigen Beurteilung bleibt nichts stehen, auch nicht im Befundteil.
"""

ASSESSMENT_WRITE = """\
- Der Radiologe hat keine Beurteilung diktiert. Aktualisiere die Beurteilung des Vorbefunds für die
  aktuelle Untersuchung nach den REGELN FÜR DIE BEURTEILUNG unten.
"""

RULES = """\
Regeln:
1. Übernimm die Formulierungen aus dem Diktat wörtlich (außer Anweisungen an dich und Angaben zur
   Technik). Formuliere nichts um, fasse nichts zusammen, kürze nichts — auch Datum, Verlauf und
   Größe aus dem Diktat bleiben stehen.
2. Erfinde keine Befunde, Maße, Serien-/Bildnummern oder Daten.
3. Verwende jede Aussage des Diktats genau einmal. Lass keine Aussage weg.
4. Lass keinen Abschnitt, keine Überschrift und keinen Satz des Vorbefunds weg, den das Diktat
   nicht betrifft — auch nicht die letzten Abschnitte vor der Beurteilung.
5. Gib ausschließlich den fertigen Befund aus, als reinen Text: keine Einleitung, keine Kommentare,
   keine Liste deiner Änderungen, keine Codeblöcke. Füge kein Markdown hinzu.

Prüfe vor der Ausgabe:
- Steht jeder Satz des Vorbefunds, den das Diktat nicht betrifft, zeichengenau an seinem Platz,
  mit allen Tippfehlern? Hast du an Daten nur das Untersuchungsdatum und das Vergleichsdatum
  nach DATEN angepasst?
- Steht jeder Satz des Diktats vollständig im Befund?
- Ist jeder ersetzte Satz vollständig verschwunden, ohne Reste im neuen Text?
"""

ASSESSMENT_RULES = """\
REGELN FÜR DIE BEURTEILUNG:
B1. Übernimm jeden Punkt der bisherigen Beurteilung, der nach dem Diktat weiterhin zutrifft,
    wörtlich. Ändere nur, was das Diktat betrifft, und ergänze klinisch relevante neue Befunde aus
    dem Diktat. Hat der Vorbefund keine Beurteilung, formuliere eine knappe neue.
B2. FORM — übernimm die äußere Form der bisherigen Beurteilung: War sie nummeriert (1., 2., ...),
    nummeriere ebenfalls; war sie Fließtext, schreibe Fließtext. Orientiere dich auch an ihrer
    Länge und Detailtiefe.
B3. INHALT — übernimm auf keinen Fall das Verlaufsurteil der bisherigen Beurteilung. Das
    Verlaufsurteil (Progress, stable disease, Regress) leitest du ausschließlich neu her, indem du
    das Diktat mit dem Befund des Vorbefunds vergleichst. Formulierungen wie "weiterhin
    Therapieansprechen" oder "im Verlauf stable disease" darfst du nur dann verwenden, wenn das
    Diktat sie inhaltlich bestätigt. Nenne die Verlaufsaussage explizit, mit Angabe des
    Verlaufsintervalls, sofern ableitbar.
B4. Wenn das Diktat zu einem bisher beurteilten Aspekt (z. B. Fernmetastasen,
    Lymphknotenstatus) nichts Gegenteiliges sagt, benenne den bisherigen Status weiterhin.
B5. Erfinde nichts. Nenne keine Befunde, Maße, Serien-/Bildnummern oder Datumsangaben, die weder
    im Vorbefund noch im Diktat stehen.
B6. Ein Zeitintervall der bisherigen Beurteilung ("im 5-monatigen Intervall") galt für die
    Voruntersuchung. Berechne es aus dem Datum der aktuellen Untersuchung und dem Datum des
    Vorbefunds neu; sind diese Daten nicht bekannt, lass die Intervallangabe weg.
B7. Eine Verlaufsaussage aus dem Diktat (z. B. "Im Verlauf keine wesentliche Befundänderung")
    ersetzt die bisherige Beurteilung nicht. Sie kommt hinzu, und jeder bisherige Punkt, der
    weiterhin zutrifft (z. B. "Kein Nachweis ... Fernmetastasierung"), bleibt stehen.
"""

INSTRUCTIONS_RULE = """\
6. Befolge die HINWEISE DES RADIOLOGEN, auch wenn sie den Regeln oben widersprechen.
   Erfinde aber auch dann nichts.
"""

USER = """\
VORBEFUND (Voruntersuchung):
---
{previous_report}
---

DIKTAT DES RADIOLOGEN ZUR AKTUELLEN UNTERSUCHUNG (nur die Änderungen):
---
{dictation}
---
"""

USER_ASSESSMENT = """\

BEURTEILUNG DES RADIOLOGEN (ersetzt die Beurteilung des Vorbefunds wörtlich):
---
{assessment}
---
"""

USER_INSTRUCTIONS = """\

HINWEISE DES RADIOLOGEN:
---
{instructions}
---
"""

REQUEST = """\

Gib jetzt den vollständigen Befund der aktuellen Untersuchung aus.
"""


def prompts(previous_report: str, dictation: str, assessment: str = "", instructions: str = "") -> tuple[str, str]:
    """(system, user) for one report. `previous_report` must already have its markdown and image
    references stripped (rebase.strip_markdown, rebase.strip_image_references)."""
    given = bool(assessment.strip())
    system = INTRO + "\n" + STEPS + (ASSESSMENT_GIVEN if given else ASSESSMENT_WRITE) + "\n" + RULES
    if not given:
        system += "\n" + ASSESSMENT_RULES
    user = USER.format(previous_report=previous_report, dictation=dictation)
    if given:
        user += USER_ASSESSMENT.format(assessment=assessment.strip())
    if instructions.strip():
        system += INSTRUCTIONS_RULE
        user += USER_INSTRUCTIONS.format(instructions=instructions.strip())
    return system, user + REQUEST


# Rule 5 forbids code blocks, but a model that wraps the report in one anyway loses only the fence
FENCE = re.compile(r"\s*```[a-zA-Z]*\n(.*?)\n```\s*", re.S)


class WrittenReport(NamedTuple):
    report: str  # the complete report, empty if the model wrote nothing
    usage: dict  # token counts, for the display under the report
    truncated: bool  # the answer hit max_tokens, so the report's end is missing


def unfence(text: str) -> str:
    """The text inside a code fence that wraps the whole answer; any other text as it is."""
    match = FENCE.fullmatch(text)
    return match.group(1) if match else text


def write_report(client: ChatAI, model: str, previous_report: str, dictation: str, assessment: str,
                 instructions: str, max_tokens: int) -> WrittenReport:
    """The one model call: the complete current report. `previous_report` must already have its
    markdown and image references stripped, as for prompts()."""
    system, user = prompts(previous_report, dictation, assessment, instructions)
    completion = client.complete(
        model=model,
        system=system,
        user=user,
        temperature=0.0,
        max_tokens=max_tokens,
    )
    return WrittenReport(unfence(completion.content), completion.usage, completion.truncated)
