"""CricPred AI design system.

Palette: Champagne, Honey Garlic, Whiskey Sour, Burnt Coffee, Balsamico.
Balsamico is the ground, Burnt Coffee the raised surface, Champagne the
text, Whiskey Sour every interactive accent, Honey Garlic secondary marks.
Serif headings, Inter text, sentence case only. Nothing bold anywhere.
"""

PALETTE = {
    "champagne": "#EACEAA",
    "honey": "#85431E",
    "whiskey": "#D39858",
    "coffee": "#34150F",
    "balsamico": "#150C0C",
}

# generic keys used by chart call-sites
PALETTE["bg"] = PALETTE["balsamico"]
PALETTE["ink"] = PALETTE["champagne"]
PALETTE["muted"] = "rgba(234,206,170,0.6)"
PALETTE["line"] = "rgba(234,206,170,0.14)"
PALETTE["line2"] = "rgba(234,206,170,0.07)"
PALETTE["team_a"] = PALETTE["whiskey"]
PALETTE["team_b"] = PALETTE["champagne"]
PALETTE["wicket"] = PALETTE["honey"]


APP_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400&family=Inter:wght@300;400&display=swap');

:root {{
    --cha: {PALETTE["champagne"]};
    --hon: {PALETTE["honey"]};
    --whi: {PALETTE["whiskey"]};
    --cof: {PALETTE["coffee"]};
    --bal: {PALETTE["balsamico"]};
    --mut: rgba(234,206,170,0.6);
    --dim: rgba(234,206,170,0.38);
    --line: rgba(234,206,170,0.14);
    --serif: "Cormorant Garamond", Georgia, serif;
    --sans: "Inter", ui-sans-serif, system-ui, sans-serif;
    --t: 150ms ease-out;
    --slide: 250ms cubic-bezier(0.4, 0, 0.2, 1);
}}

/* nothing bold, anywhere */
.stApp *, .stApp b, .stApp strong, .stApp th,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6 {{
    font-weight: 400 !important;
}}

.stApp {{
    background:
        radial-gradient(ellipse at 80% 0%, rgba(133,67,30,0.16), transparent 55%),
        var(--bal);
    color: var(--cha);
}}
header[data-testid="stHeader"], [data-testid="stToolbar"] {{ display: none; }}
[data-testid="stMainBlockContainer"] {{
    max-width: 1200px; padding-top: 28px; padding-bottom: 96px;
}}
.stApp, .stApp p, .stApp li, .stApp input, .stApp button, .stApp textarea {{
    font-family: var(--sans);
}}
h1, h2, h3, h4 {{ color: var(--cha); font-family: var(--serif); }}
.stApp p {{ color: var(--cha); }}

[data-testid="stIconMaterial"] {{
    font-family: "Material Symbols Rounded" !important;
    font-style: normal !important; letter-spacing: normal !important;
    text-transform: none !important;
    -webkit-font-feature-settings: "liga" !important; font-feature-settings: "liga" !important;
}}

/* ---------- masthead: the name, nothing else ---------- */
.masthead {{
    display: flex; align-items: baseline; justify-content: space-between; gap: 16px;
    font: 400 22px/1 var(--serif);
    letter-spacing: .01em;
    color: var(--cha);
    padding: 4px 0 22px;
}}
a.sitelink {{
    font: 400 13px/1 var(--sans); color: var(--mut);
    text-decoration: none; border-bottom: 1px solid var(--line); padding-bottom: 2px;
    transition: color var(--t), border-color var(--t);
}}
a.sitelink:hover {{ color: var(--whi); border-color: var(--whi); }}

/* ---------- segmented controls (nav + every radio) ---------- */
div[data-testid="stRadio"] > div[role="radiogroup"] {{
    position: relative;
    display: inline-grid; grid-auto-flow: column; grid-auto-columns: 1fr;
    gap: 0; padding: 4px;
    border: 1px solid var(--line); border-radius: 999px;
    background: var(--cof);
    --segs: 3; --seg-i: 0;
}}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(2):last-child) {{ --segs: 2; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(3):last-child) {{ --segs: 3; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(4):last-child) {{ --segs: 4; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(5):last-child) {{ --segs: 5; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(6):last-child) {{ --segs: 6; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(1) input:checked) {{ --seg-i: 0; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(2) input:checked) {{ --seg-i: 1; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(3) input:checked) {{ --seg-i: 2; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(4) input:checked) {{ --seg-i: 3; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(5) input:checked) {{ --seg-i: 4; }}
div[data-testid="stRadio"] [role="radiogroup"]:has(> :nth-child(6) input:checked) {{ --seg-i: 5; }}
div[data-testid="stRadio"] [role="radiogroup"]::before {{
    content: ""; position: absolute;
    top: 4px; bottom: 4px; left: 4px;
    width: calc((100% - 8px) / var(--segs));
    background: var(--whi); border-radius: 999px;
    transform: translateX(calc(var(--seg-i) * 100%));
    transition: transform var(--slide);
}}
/* works with both Streamlit radio DOMs (label as child, or div > label) */
div[data-testid="stRadio"] [role="radiogroup"] > * {{
    position: relative; z-index: 1; margin: 0;
    display: flex; align-items: stretch; justify-content: stretch;
}}
div[data-testid="stRadio"] [role="radiogroup"] label {{
    flex: 1; margin: 0 !important;
    display: flex; align-items: center; justify-content: center;
    padding: 10px 22px; min-height: 42px;
    border-radius: 999px; background: transparent; cursor: pointer;
}}
div[data-testid="stRadio"] [role="radiogroup"] label > div {{ display: flex; align-items: center; gap: 0; }}
div[data-testid="stRadio"] [role="radiogroup"] label div:not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])) {{
    display: none !important;
}}
div[data-testid="stRadio"] [role="radiogroup"] label p {{
    font: 400 12.5px/1 var(--sans) !important;
    letter-spacing: .01em;
    color: var(--mut) !important; white-space: nowrap;
    transition: color var(--t);
}}
div[data-testid="stRadio"] [role="radiogroup"] label:hover p {{ color: var(--cha) !important; }}
div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) p {{ color: var(--bal) !important; }}

/* ---------- tabs ---------- */
div[data-testid="stTabs"] [role="tablist"] {{
    display: inline-flex; width: fit-content; gap: 0; padding: 4px;
    border: 1px solid var(--line) !important; border-radius: 999px;
    background: var(--cof);
}}
div[data-testid="stTabs"] [role="tab"] {{
    padding: 9px 20px; border-radius: 999px; background: transparent;
    color: var(--mut);
    font: 400 12.5px/1 var(--sans);
    letter-spacing: .01em;
    transition: color var(--t), background var(--slide);
}}
div[data-testid="stTabs"] [role="tab"] p {{ font: inherit !important; color: inherit !important; letter-spacing: inherit; }}
div[data-testid="stTabs"] [role="tab"]:hover {{ color: var(--cha); }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ background: var(--whi); color: var(--bal); }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"],
div[data-testid="stTabs"] [data-baseweb="tab-border"] {{ display: none; }}

/* ---------- labels + inputs ---------- */
label, div[data-testid="stWidgetLabel"] p {{
    font: 400 11.5px/1.5 var(--sans) !important;
    letter-spacing: .01em !important;
    color: var(--mut) !important;
}}
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-baseweb="select"] > div {{
    background: var(--cof) !important;
    border: 1px solid var(--line) !important;
    border-radius: 10px !important;
    color: var(--cha) !important;
    font-size: 14px; min-height: 42px;
    transition: border-color var(--t);
}}
div[data-testid="stNumberInput"] > div {{ border-radius: 10px; }}
div[data-testid="stNumberInput"] button {{ background: var(--cof) !important; color: var(--mut) !important; }}
div[data-baseweb="select"] > div:hover, div[data-testid="stTextInput"] input:hover {{ border-color: var(--hon) !important; }}
div[data-baseweb="select"] span, div[data-baseweb="select"] div {{ color: var(--cha) !important; }}
input::placeholder {{ color: var(--dim) !important; }}
div[data-baseweb="popover"], div[data-baseweb="menu"], ul[role="listbox"] {{
    background: var(--cof) !important;
    border: 1px solid var(--line) !important; border-radius: 10px !important;
    box-shadow: none !important;
}}
li[role="option"], div[role="option"] {{ color: var(--cha) !important; background: transparent !important; }}
li[role="option"]:hover, div[role="option"]:hover, li[aria-selected="true"] {{
    background: rgba(211,152,88,0.16) !important;
}}
[data-baseweb="tag"] {{
    background: transparent !important;
    border: 1px solid var(--hon) !important; border-radius: 999px !important;
}}
[data-baseweb="tag"] span, [data-baseweb="tag"] div {{ color: var(--cha) !important; font-size: 12.5px; }}
[data-baseweb="tag"] svg {{ fill: var(--mut) !important; }}
input:disabled {{ -webkit-text-fill-color: var(--mut) !important; }}

/* ---------- buttons ---------- */
div[data-testid="stButton"] button, div[data-testid="stDownloadButton"] button {{
    background: transparent; border: 1px solid var(--line);
    border-radius: 999px; min-height: 42px;
    color: var(--cha);
    font: 400 12.5px/1 var(--sans);
    letter-spacing: .01em;
    transition: border-color var(--t), background var(--t), color var(--t);
    box-shadow: none;
}}
div[data-testid="stButton"] button p, div[data-testid="stDownloadButton"] button p {{ font: inherit !important; }}
div[data-testid="stButton"] button:hover, div[data-testid="stDownloadButton"] button:hover {{
    border-color: var(--whi); color: var(--whi); background: transparent;
}}
div[data-testid="stButton"] button[kind="primary"] {{
    background: var(--whi); border-color: var(--whi); color: var(--bal);
    min-height: 46px;
}}
div[data-testid="stButton"] button[kind="primary"]:hover {{
    background: var(--cha); border-color: var(--cha); color: var(--bal);
}}
div[data-testid="stButton"] button:disabled {{
    background: transparent; border-color: var(--line); color: var(--dim);
}}

/* ---------- metrics ---------- */
div[data-testid="stMetric"] {{ background: transparent; padding: 8px 0; }}
div[data-testid="stMetric"] [data-testid="stMetricLabel"] p {{
    font: 400 11.5px/1.5 var(--sans) !important;
    letter-spacing: .01em !important;
    color: var(--mut) !important;
}}
div[data-testid="stMetric"] [data-testid="stMetricValue"],
div[data-testid="stMetric"] [data-testid="stMetricValue"] div {{
    color: var(--cha) !important;
    font-family: var(--serif) !important; font-size: 40px !important;
}}

/* ---------- expander, editor, slider, alerts ---------- */
[data-testid="stExpander"] {{
    background: var(--cof);
    border: 1px solid var(--line) !important; border-radius: 14px !important;
    overflow: hidden;
}}
[data-testid="stExpander"] summary {{ padding: 12px 18px; }}
[data-testid="stExpander"] summary p {{
    font: 400 11.5px/1.5 var(--sans) !important;
    letter-spacing: .01em; color: var(--mut) !important;
}}
[data-testid="stExpander"] summary:hover p {{ color: var(--cha) !important; }}
[data-testid="stExpander"] summary span[data-testid="stIconMaterial"] {{
    font-size: 0 !important; width: 1rem; height: 1rem;
    display: inline-flex; align-items: center; justify-content: center; flex: none;
}}
[data-testid="stExpander"] summary span[data-testid="stIconMaterial"]::after {{
    content: "+"; font: 400 14px/1 var(--sans); color: var(--whi);
}}
[data-testid="stExpander"] details[open] summary span[data-testid="stIconMaterial"]::after {{ content: "–"; }}
[data-testid="stDataFrame"], [data-testid="stDataEditor"] {{
    border: 1px solid var(--line); border-radius: 14px; overflow: hidden;
}}
div[data-testid="stSlider"] [role="slider"] {{ background: var(--whi); box-shadow: none; }}
div[data-testid="stSlider"] [data-testid="stSliderThumbValue"] {{ color: var(--whi) !important; font-family: var(--sans) !important; }}
div[data-testid="stSlider"] [data-testid="stSliderTickBarMin"],
div[data-testid="stSlider"] [data-testid="stSliderTickBarMax"] {{ color: var(--dim) !important; }}
div[data-testid="stAlert"] {{
    background: var(--cof) !important; border: none;
    border-left: 2px solid var(--whi); border-radius: 0 10px 10px 0;
}}
div[data-testid="stAlert"] p {{ color: var(--cha) !important; font-size: 14px; }}
div[data-testid="stCaptionContainer"] p {{ color: var(--mut) !important; font-size: 12.5px !important; }}
[data-testid="stMarkdownContainer"] h4 {{
    font: 400 11.5px/1.5 var(--sans);
    letter-spacing: .01em; color: var(--mut);
}}
[data-testid="stSpinner"] p {{ color: var(--whi) !important; }}

/* ---------- hero ---------- */
.hero {{ padding: 72px 0 24px; }}
.hero .h1 {{
    font: 400 clamp(52px, 7.4vw, 104px)/1.02 var(--serif);
    letter-spacing: 0;
    color: var(--cha);
}}
.empty {{
    padding: 80px 0;
    font: 400 clamp(36px, 5vw, 64px)/1.05 var(--serif);
    letter-spacing: 0; color: var(--mut);
}}

/* ---------- sections ---------- */
.sect {{ padding: 72px 0 14px; }}
.sect h2 {{
    margin: 0;
    font: 400 clamp(30px, 3.6vw, 44px)/1.05 var(--serif) !important;
    letter-spacing: 0; color: var(--cha);
}}
.lineup-meta {{ font: 400 12.5px/1.8 var(--sans); color: var(--mut); padding: 6px 0 14px; }}
.lineup-meta b {{ color: var(--cha); }}

/* ---------- tables ---------- */
.sheetwrap {{
    width: 100%; max-height: 520px; overflow: auto;
    margin: 6px 0 26px;
    background: var(--cof); border-radius: 14px;
    scrollbar-width: thin; scrollbar-color: var(--hon) transparent;
}}
table.sheet {{ width: 100%; border-collapse: collapse; }}
table.sheet th {{
    position: sticky; top: 0; z-index: 1;
    background: var(--cof);
    color: var(--mut);
    font: 400 11px/1.5 var(--sans);
    letter-spacing: .01em;
    text-align: left; padding: 12px 16px;
    border-bottom: 1px solid var(--line); white-space: nowrap;
}}
table.sheet td {{
    font: 400 13.5px/1.5 var(--sans);
    font-variant-numeric: tabular-nums;
    color: var(--cha); padding: 10px 16px;
    border-bottom: 1px solid rgba(234,206,170,0.06); white-space: nowrap;
}}
table.sheet tr:hover td {{ background: rgba(211,152,88,0.07); }}

/* ---------- result ---------- */
.verdict {{ display: flex; align-items: flex-end; gap: 32px; flex-wrap: wrap; padding: 12px 0; }}
.verdict .vk {{
    font: 400 11.5px/2 var(--sans); letter-spacing: .01em; color: var(--mut);
}}
.verdict .vh {{
    font: 400 clamp(28px, 3.4vw, 40px)/1.1 var(--serif);
    letter-spacing: 0; color: var(--cha);
}}
.verdict .vh em {{ font-style: normal; color: var(--whi); }}
.verdict .vp {{ font: 400 52px/1 var(--serif); color: var(--whi); font-variant-numeric: tabular-nums; }}
.verdict .vp small {{ font: 400 14px/1 var(--sans); color: var(--mut); margin-right: 12px; }}
.tug {{ margin: 6px 0 28px; }}
.tugbar {{ display: flex; height: 4px; border-radius: 4px; overflow: hidden; background: var(--cof); }}
.tugbar .a {{ background: var(--whi); }}
.tugbar .t {{ background: var(--hon); }}
.tugbar .b {{ background: var(--cha); }}
.tugbar div {{ transition: width var(--slide); }}
.tuglbl {{
    display: flex; justify-content: space-between; gap: 10px;
    font: 400 12.5px/1 var(--sans); color: var(--mut); padding-top: 10px;
}}
.tuglbl b {{ color: var(--cha); }}
.inn-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px; padding: 28px 0 8px; }}
.inn-head h3 {{
    margin: 0; font: 400 28px/1.1 var(--serif);
    letter-spacing: 0; color: var(--cha);
}}
.inn-head .sc {{ font: 400 14px/1.6 var(--sans); color: var(--whi); white-space: nowrap; }}

/* ---------- model page ---------- */
.mcard {{ background: var(--cof); border-radius: 14px; padding: 26px 26px 22px; margin-top: 40px; }}
.mcard h3 {{
    margin: 0 0 18px; font: 400 30px/1.1 var(--serif);
    letter-spacing: 0; color: var(--whi);
}}
.factgrid {{ display: grid; grid-template-columns: 1fr auto; gap: 10px 20px; }}
.factgrid span:nth-child(odd) {{
    font: 400 11px/1.6 var(--sans); letter-spacing: .01em;
    color: var(--mut); align-self: center;
}}
.factgrid span:nth-child(even) {{
    text-align: right; font: 400 15px/1.4 var(--sans);
    font-variant-numeric: tabular-nums; color: var(--cha);
}}

/* ---------- footer ---------- */
.footer {{
    margin-top: 110px; padding-top: 22px;
    border-top: 1px solid var(--line);
    display: flex; align-items: center; gap: 14px;
    font: 400 13px/1 var(--sans); color: var(--mut);
}}
.footer span {{ margin-right: auto; }}
.footer a.sitelink {{ margin-right: 6px; }}
.footer a.applogo {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 34px; height: 34px; border-radius: 999px;
    border: 1px solid var(--line); opacity: .8;
    transition: border-color var(--t), opacity var(--t);
}}
.footer a.applogo:hover {{ border-color: var(--whi); opacity: 1; }}
.footer a.applogo img {{ width: 15px; height: 15px; display: block; }}

/* ---------- hero lines: fade in from below, fade out toward the top ---------- */
.hero .lines {{ margin-top: 56px; }}
.hero .lines .ln {{
    font: 400 clamp(26px, 2.9vw, 38px)/1.2 var(--serif);
    color: var(--cha);
    margin: 0 0 30px;
}}
.hero .lines .ln:nth-child(even) {{ color: var(--whi); }}

/* scroll-driven motion: progressive enhancement, static elsewhere */
@supports (animation-timeline: view()) {{
    .hero .lines .ln {{
        animation: drift linear both;
        animation-timeline: view();
        animation-range: entry 0% exit 100%;
    }}
    .sect, .verdict, .inn-head, .mcard, div[data-testid="stMetric"] {{
        animation: rise-in linear both;
        animation-timeline: view();
        animation-range: entry 0% entry 60%;
    }}
}}
@keyframes drift {{
    0%   {{ opacity: 0; transform: translateY(28px); }}
    30%  {{ opacity: 1; transform: none; }}
    62%  {{ opacity: 1; transform: none; }}
    100% {{ opacity: 0; transform: translateY(-16px); }}
}}
@keyframes rise-in {{
    from {{ opacity: 0; transform: translateY(16px); }}
    to   {{ opacity: 1; transform: none; }}
}}
@media (prefers-reduced-motion: reduce) {{
    .hero .lines .ln, .sect, .verdict, .inn-head, .mcard,
    div[data-testid="stMetric"] {{ animation: none !important; }}
}}

@media (max-width: 760px) {{
    .hero {{ padding-top: 36px; }}
    .hero .h1 {{ font-size: 50px; }}
    .hero .lines {{ margin-top: 32px; }}
    .hero .lines .ln {{ font-size: 24px; margin-bottom: 20px; }}
    .sect {{ padding-top: 48px; }}
    div[data-testid="stRadio"] > div[role="radiogroup"] {{ width: 100%; }}
    div[data-testid="stRadio"] [role="radiogroup"] label {{ padding: 10px 4px; min-height: 44px; }}
    div[data-testid="stRadio"] [role="radiogroup"] label p {{ font-size: 11px !important; letter-spacing: .06em; }}
    div[data-testid="stTabs"] [role="tab"] {{ padding: 9px 12px; font-size: 11px; }}
}}
</style>
"""
