"""Generate the Forecast Anything plan v3 PDF."""

import sys

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

FONT_DIR = "/System/Library/Fonts/Supplemental/"
pdfmetrics.registerFont(TTFont("Arial", FONT_DIR + "Arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", FONT_DIR + "Arial Bold.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", FONT_DIR + "Arial Italic.ttf"))
pdfmetrics.registerFontFamily(
    "Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic"
)

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#5f6b7a")
ACCENT = colors.HexColor("#2457a6")
DONE = colors.HexColor("#2f7d4f")
NEXT = colors.HexColor("#b26a00")
TODO = colors.HexColor("#6b7280")
RULE = colors.HexColor("#d6dbe1")
SOFT = colors.HexColor("#f2f5f9")
CALLOUT = colors.HexColor("#eef3fb")

base = dict(fontName="Arial", textColor=INK, alignment=TA_LEFT)
def st(name, **kw):
    return ParagraphStyle(name, **{**base, **kw})


S = {
    "title": st("title", **{"fontName": "Arial-Bold"}, fontSize=24, leading=29, spaceAfter=4),
    "subtitle": st("subtitle", fontSize=14, leading=18, textColor=MUTED, spaceAfter=6),
    "meta": st("meta", fontSize=9, leading=12, textColor=MUTED, spaceAfter=14),
    "body": st("body", fontSize=10, leading=14.2, spaceAfter=6),
    "lead": st("lead", **{"fontName": "Arial-Bold"}, fontSize=10.5, leading=15, spaceAfter=8),
    "h1": st("h1", **{"fontName": "Arial-Bold"}, fontSize=15, leading=19, spaceBefore=10, spaceAfter=6, keepWithNext=1),
    "h2": st("h2", **{"fontName": "Arial-Bold"}, fontSize=11, leading=14, spaceBefore=6, spaceAfter=3, textColor=ACCENT, keepWithNext=1),
    "bullet": st("bullet", fontSize=10, leading=13.8, leftIndent=12, bulletIndent=2, spaceAfter=2.5),
    "cell": st("cell", fontSize=8.8, leading=11.2),
    "cellb": st("cellb", **{"fontName": "Arial-Bold"}, fontSize=8.8, leading=11.2),
    "callout": st("callout", fontSize=9.6, leading=13.6),
    "small": st("small", fontSize=8.6, leading=11.5, textColor=MUTED, spaceAfter=6),
}

STATUS_COLOR = {"Completata": DONE, "Prossima": NEXT, "Da fare": TODO, "Facoltativa": TODO, "Tolta": TODO}


def p(text, style="body"):
    return Paragraph(text, S[style])


def bullets(items):
    return [Paragraph(item, S["bullet"], bulletText="•") for item in items]


def callout(text):
    t = Table([[Paragraph(text, S["callout"])]], colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CALLOUT),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LINEBEFORE", (0, 0), (0, -1), 2.5, ACCENT),
    ]))
    return t


def table(rows, widths, header=True):
    data = []
    for r, row in enumerate(rows):
        data.append([Paragraph(str(c), S["cellb" if header and r == 0 else "cell"]) for c in row])
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), SOFT))
    t.setStyle(TableStyle(style))
    return t


def heading(number, title, status):
    color = STATUS_COLOR[status].hexval()[2:]
    return p(f'Fase {number} - {title} <font color="#{color}" size="9">[{status}]</font>', "h1")


def phase(number, title, status, sections, delivery, criterion, note=None):
    out = [heading(number, title, status)]
    for name, items in sections:
        if name:
            out.append(p(name, "h2"))
        out.extend(bullets(items))
    tail = [Spacer(1, 3), p(f"<b>Consegna.</b> {delivery}"), p(f"<b>Criterio di accettazione.</b> {criterion}")]
    if note:
        tail.append(callout(note))
    out.append(KeepTogether(tail))
    return out


def on_page(canvas, doc):
    canvas.saveState()
    canvas.setFont("Arial", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 12 * mm, "Forecast Anything · Piano verso il lancio · v3 · documento interno")
    canvas.drawRightString(190 * mm, 12 * mm, str(doc.page))
    if doc.page > 1:
        canvas.setFont("Arial-Bold", 7.5)
        canvas.drawString(20 * mm, 285 * mm, "FORECAST ANYTHING")
        canvas.setStrokeColor(RULE)
        canvas.line(20 * mm, 283 * mm, 190 * mm, 283 * mm)
    canvas.restoreState()


story = []
story += [
    p("Forecast Anything", "title"),
    p("Piano verso il lancio: il valore dell’infrastruttura", "subtitle"),
    p("Versione 3 · 20 novembre 2026 · sostituisce il piano sull’accuratezza (v2) dopo l’esito delle fasi 0–5", "meta"),
    p("Le fasi 0–5 hanno mostrato che Timestral 123M, usato da solo, è già il modello più forte sui nostri dati, e che "
      "ensemble, correzione dei residui, calibrazione e covariate non lo migliorano in modo significativo. "
      "L’obiettivo cambia: non battere il modello, ma dimostrare che <b>conviene usarlo dentro Forecast Anything</b> "
      "invece che da solo."),
    p("L’obiettivo finale è mostrare, con numeri riproducibili e un holdout usato una sola volta, che per le domande "
      "reali Forecast Anything dà risposte migliori di Timestral da solo: mai peggiori sulla singola serie, meglio "
      "calibrate sulle quantità composte, senza dati dal futuro e verificabili nel tempo. Poi presentarlo su Hacker News "
      "e Reddit.", "lead"),
    p("Cosa cambia rispetto alla versione 2", "h2"),
    *bullets([
        "Le fasi 0–5 sono completate. Il loro esito resta in questo documento interno e negli artefatti locali, non nei file pubblici.",
        "Gli obiettivi O1–O6 sull’accuratezza sono sostituiti dagli obiettivi V1–V6 sul valore dell’infrastruttura.",
        "La Fase 5b (covariate proposte dall’LLM) è tolta: le covariate strutturate reali non hanno spostato i numeri.",
        "Le traiettorie congiunte diventano la fase centrale: sono ciò che permette al Future Graph di comporre l’incertezza.",
        "Nuove fasi: grafo più espressivo, confronto dimostrativo con il modello da solo e adozione (installazione e compatibilità).",
        "Il lancio avviene da un repository pubblico nuovo con storia pulita; questo repository resta privato.",
    ]),
    p("Quadro delle fasi", "h2"),
]
overview = [["Fase", "Titolo", "Obiettivi serviti", "Stato"]]
for row in [
    ("0–5", "Misura, pipeline, residui, calibrazione, scelta automatica, covariate", "Base", "Completata"),
    ("6", "Mai peggio del miglior modello", "V1", "Prossima"),
    ("7", "Incertezza composta (traiettorie congiunte)", "V2", "Da fare"),
    ("8", "Grafo più espressivo", "V3", "Da fare"),
    ("9", "Forecast Anything contro il modello da solo", "V4", "Da fare"),
    ("10", "Adozione: installazione e compatibilità", "V5", "Da fare"),
    ("11", "Valutazione finale e lancio", "Tutti, V6", "Da fare"),
    ("–", "Ensemble con un altro modello fondazionale", "Esperimento", "Facoltativa"),
    ("–", "Covariate proposte dall’LLM (ex 5b)", "–", "Tolta"),
]:
    color = STATUS_COLOR[row[3]].hexval()[2:]
    overview.append([row[0], row[1], row[2], f'<font color="#{color}"><b>{row[3]}</b></font>'])
story.append(table(overview, [14, 92, 34, 30]))

story.append(PageBreak())
story += [
    p("Obiettivi", "h1"),
    p("Ogni obiettivo ha un criterio misurabile. Le decisioni si prendono solo sullo sviluppo; la validazione serve a "
      "controllare; l’holdout si usa una sola volta, nella Fase 11.", "small"),
    table([
        ["Obiettivo", "Criterio finale", "Stato attuale"],
        ["V1. Mai peggio del miglior modello", "MASE della scelta automatica ≤ 1,01 rispetto al miglior Timestral singolo in 4 domini principali su 4; CRPS ≤ 1,05.",
         "3 su 4: macro 1,0121 (la pipeline vince sullo sviluppo e perde in validazione)."],
        ["V2. Incertezza composta calibrata", "Sulle quantità composte (somme, totali, saldi, eventi di soglia) copertura entro ±3 punti e CRPS/Brier migliori dell’uso del modello da solo, limite inferiore bootstrap > 0, in almeno 3 domini su 4.",
         "Non raggiunto: il campionatore di residui è sperimentale e non ha superato il suo criterio."],
        ["V3. Domande reali con un grafo", "Tre domande tipo risolte end-to-end con un solo grafo, verificate contro calcoli fatti a mano.",
         "In parte: somme allineate, saldi ed eventi esistono; mancano aggregazione temporale e combinazioni con segno."],
        ["V4. Confronto dimostrabile", "Tre casi d’uso su dati reali, via MCP, con tabella «Timestral da solo» contro «Forecast Anything» e replay deterministico.",
         "Da fare."],
        ["V5. Adozione", "Installazione e prima previsione in meno di 10 minuti su macchina pulita, provata da 3–5 persone esterne.",
         "In parte: setup macOS e voce MCP per Codex; Linux e altri client da verificare."],
        ["V6. Riproducibilità", "Una persona esterna rigenera i numeri pubblici con il comando fornito.",
         "In parte: repliche identiche e replay bit per bit; manca il comando unico su macchina pulita."],
    ], [38, 74, 58]),
    Spacer(1, 8),
    callout("<b>Perché la composizione.</b> Chi usa Timestral da solo e deve rispondere a «quanto venderò in totale?» o "
            "«che probabilità ho di andare sotto la soglia di cassa?» di solito somma i quantili o tratta le serie come "
            "indipendenti. Entrambi gli approcci sono mal calibrati in modo misurabile. Se il Future Graph dà risposte "
            "calibrate su queste domande, il vantaggio è quantificabile anche con lo stesso modello sotto."),
    p("Esito delle fasi 0–5", "h1"),
    table([
        ["Fase", "Cosa è stato fatto", "Esito"],
        ["0. Banco di misura", "Split congelati con hash, M5, M4 Daily, energia, Wikipedia e sette domini GIFT-Eval; MASE, sMAPE, WQL, CRPS, bootstrap a blocchi, Diebold-Mariano con Holm.", "Completata; repliche stabili."],
        ["1. Ensemble e pipeline", "Ensemble statistici e Timestral, stacking vincolato, guardia sugli outlier, provider pipeline via MCP e API.", "L’ensemble non batte Timestral."],
        ["2. Correzione dei residui", "Ridge scalato per serie con gate di sicurezza su 5 origini e 60%.", "Il gate non approva la correzione nei domini principali."],
        ["3. Calibrazione", "CQR e ACI per serie, adottati solo se migliorano il CRPS sullo sviluppo.", "Nessun miglioramento sistematico del CRPS."],
        ["4. Timestral 123M e scelta automatica", "Cinque candidati, scelta solo sullo sviluppo, checkpoint riusabili per identità.", "Sceglie il 123M in retail, energia e web; macro fuori soglia."],
        ["5. Regola di significatività e covariate", "Regola a livelli con bootstrap condiviso; covariate di calendario con festività FR; equivalenza verificata con replay bit per bit.", "Covariate senza guadagno significativo (retail 0,9985, energia 0,9984, web 1,035)."],
    ], [38, 82, 50]),
    Spacer(1, 6),
    p("<b>Lezione.</b> Timestral impara già stagionalità, livello e trend dalla storia; gli strumenti classici sopra il modello "
      "correggono errori che il modello in buona parte non fa. Il codice prodotto resta utile: scelta automatica che non "
      "peggiora il modello, controlli temporali, checkpoint riproducibili, covariate di calendario disattivate per default."),
]

story += phase(
    6, "Mai peggio del miglior modello", "Prossima",
    [(None, [
        "Capire perché su macro la pipeline vince sullo sviluppo e perde in validazione, usando solo i dati di sviluppo.",
        "Aggiungere un controllo di stabilità alla scelta: il candidato complesso deve vincere in modo coerente nelle origini di sviluppo più recenti, non solo in media.",
        "In caso di dubbio la scelta resta sul modello più semplice. La regola si fissa prima di guardare la validazione e non si ritocca dopo.",
        "Esporre all’utente, nei risultati MCP e nella console, quanto è affidabile la scelta: candidato, margine sullo sviluppo, numero di origini.",
    ])],
    "Regola di scelta con controllo di stabilità e indicatore di affidabilità della scelta.",
    "MASE ≤ 1,01 e CRPS ≤ 1,05 rispetto al miglior Timestral singolo in 4 domini principali su 4; holdout intatto.",
)
story += phase(
    7, "Incertezza composta (traiettorie congiunte)", "Da fare",
    [
        ("Metodo", [
            "Campionare traiettorie congiunte coerenti nel tempo e tra serie: copula gaussiana sui residui standardizzati, confrontata con Schaake shuffle e con il campionatore di residui esistente.",
            "Usare le traiettorie negli operatori del Future Graph: somme allineate, saldi cumulati ed eventi di soglia.",
            "Riconciliazione gerarchica (MinT) dove esiste una gerarchia, confrontata con bottom-up.",
        ]),
        ("Confronto con il modello da solo", [
            "Riferimenti che rappresentano l’uso realistico di Timestral da solo: somma dei quantili marginali, serie indipendenti, sola previsione puntuale.",
            "Banco su dati già disponibili: M5 (categorie sommate contro totale), energia (totale giornaliero dagli orari), saldo cumulato, eventi di soglia.",
            "Metriche: copertura, CRPS sulle quantità composte, Brier e reliability per gli eventi.",
        ]),
    ],
    "Campionatore congiunto, operatori che compongono l’incertezza e report di confronto.",
    "Copertura entro ±3 punti e CRPS/Brier migliori dei riferimenti «modello da solo», con limite inferiore bootstrap > 0, in almeno 3 domini su 4. Il componente entra nel prodotto solo se il criterio è raggiunto.",
    note="<b>Rischio.</b> È la fase più incerta: l’esperimento precedente sulle traiettorie non aveva superato il suo criterio. "
         "Se non funziona, il valore dell’infrastruttura resta qualitativo (correttezza temporale, memoria, verifica) e il lancio "
         "si posiziona di conseguenza.",
)
story += phase(
    8, "Grafo più espressivo", "Da fare",
    [(None, [
        "Aggregazione temporale (da ora a giorno, da giorno a settimana) che conserva l’identità dei campioni.",
        "Combinazioni con segno, per esempio ricavi meno costi, e allineamento esplicito dei calendari.",
        "Ogni operatore lavora solo sulle rappresentazioni che supporta davvero; nessuna conversione implicita.",
        "Tre grafi tipo: «cassa sotto zero nei prossimi 30 giorni», «rottura di stock nella settimana», «picco di consumo giornaliero».",
    ])],
    "Nuovi operatori con contratti e test, e tre grafi tipo documentati.",
    "Le tre domande tipo si risolvono end-to-end con un solo grafo; i risultati coincidono con calcoli fatti a mano su traiettorie note.",
)
story += phase(
    9, "Forecast Anything contro il modello da solo", "Da fare",
    [(None, [
        "Tre casi d’uso su dati reali, eseguiti tramite MCP da un assistente, con replay deterministico.",
        "Per ogni caso una tabella «Timestral da solo» contro «Forecast Anything»: calibrazione della risposta composta, errori di leakage temporale bloccati, verifica successiva dell’esito, ripetizione automatica con dati nuovi.",
        "I numeri vengono solo dal report della Fase 7; nessun numero scelto a mano.",
        "Video breve e pagina del sito per ogni caso.",
    ])],
    "Tre demo riproducibili con tabella di confronto, video e pagina.",
    "Ogni demo si riproduce con un comando e ogni numero mostrato corrisponde a un artefatto del report.",
)
story += phase(
    10, "Adozione: installazione e compatibilità", "Da fare",
    [(None, [
        "Installazione pulita su macOS e Linux, con pesi Timestral preparati in modo esplicito.",
        "Configurazione MCP verificata per Claude Desktop, Claude Code e Codex.",
        "Messaggi d’errore chiari per i casi più comuni: pesi mancanti, porta occupata, CSV non mappato.",
        "Prova con 3–5 persone esterne: tempi, blocchi e domande annotati e risolti.",
    ])],
    "Quickstart verificato, matrice di compatibilità aggiornata e FAQ.",
    "Installazione e prima previsione in meno di 10 minuti su macchina pulita per tutte le persone della prova.",
)
story += phase(
    11, "Valutazione finale e lancio", "Da fare",
    [
        ("Valutazione finale", [
            "Congelare configurazione, modelli e criteri prima di toccare l’holdout e decidere in anticipo quali risultati diventano pubblici.",
            "Eseguire una sola volta l’holdout: parità con il miglior modello (V1) e calibrazione delle risposte composte (V2).",
            "Comando unico (Docker + uv) che rigenera dati, split, modelli e tabelle pubbliche (V6).",
        ]),
        ("Lancio", [
            "Repository pubblico nuovo con un primo commit pulito; nessun risultato negativo nei file tracciati; licenze di pesi e dataset verificate.",
            "Messaggio: osservatorio previsionale locale, gestito dall’assistente, che compone le previsioni, non usa dati dal futuro e tiene il conto di quanto ha avuto ragione. Timestral è il modello che usiamo, non quello da battere.",
            "Show HN in un giorno feriale, mattina degli Stati Uniti, con primo commento dell’autore. Reddit: r/MachineLearning [P], r/datascience, r/Python, r/LocalLLaMA, rispettando le regole e distanziando i post.",
            "Dopo il lancio: issue e FAQ, correzioni rapide dei problemi di installazione.",
        ]),
    ],
    "Report finale interno, repository pubblico, sito, demo e post.",
    "Ogni affermazione pubblica corrisponde a un numero del report sull’holdout; il quickstart funziona su macchina pulita; il materiale rispetta le regole delle comunità scelte.",
)
story += [
    p("Fuori dal percorso critico", "h1"),
    *bullets([
        "<b>Ensemble con un altro modello fondazionale</b> (per esempio Chronos o TimesFM): una o due giornate, criterio di stop fissato prima. Se migliora sullo sviluppo in modo significativo diventa un candidato della scelta automatica; altrimenti si chiude. Richiede verifica delle licenze dei pesi.",
        "<b>Covariate proposte dall’LLM</b>: tolte. Si riconsiderano solo se un caso d’uso reale lo richiede.",
    ]),
]

out = sys.argv[1]
doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                        topMargin=20 * mm, bottomMargin=20 * mm,
                        title="Forecast Anything — Piano verso il lancio (v3)", author="Forecast Anything")
doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
print("ok", out)
