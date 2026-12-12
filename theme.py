"""CricpredAI design system.

Palette: Champagne, Honey Garlic, Whiskey Sour, Burnt Coffee, Balsamico.
Type: Work Sans (light) for words, JetBrains Mono for numbers. Regular or
lighter weights only, sentence case. Square cards, inputs and images; pill
buttons, tags and navigation. Frosted glass over a slow liquid background.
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
PALETTE["muted"] = "rgba(234,206,170,0.62)"
PALETTE["line"] = "rgba(234,206,170,0.14)"
PALETTE["line2"] = "rgba(234,206,170,0.06)"
PALETTE["team_a"] = PALETTE["whiskey"]
PALETTE["team_b"] = PALETTE["champagne"]
PALETTE["wicket"] = PALETTE["honey"]

FONT = "'Work Sans', ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace"


def _font_faces() -> str:
    faces = []
    ranges = {
        "latin": "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
        "ext": "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF",
    }
    for family, file_stem, weights in (("Work Sans", "WorkSans", "300 600"), ("JetBrains Mono", "JetBrainsMono", "300 400")):
        for subset, unicode_range in ranges.items():
            faces.append(
                "@font-face {{ font-family: '{family}'; font-style: normal; font-weight: {weights}; font-display: swap;"
                " src: url('app/static/fonts/{stem}-{subset}.woff2') format('woff2'); unicode-range: {range}; }}".format(
                    family=family, weights=weights, stem=file_stem, subset=subset, range=unicode_range
                )
            )
    return "\n".join(faces)


APP_CSS = f"""
<style>
{_font_faces()}

:root {{
    --cha: {PALETTE["champagne"]};
    --hon: {PALETTE["honey"]};
    --whi: {PALETTE["whiskey"]};
    --cof: {PALETTE["coffee"]};
    --bal: {PALETTE["balsamico"]};
    --mut: rgba(234,206,170,0.62);
    --dim: rgba(234,206,170,0.38);
    --line: rgba(234,206,170,0.14);
    --line-soft: rgba(234,206,170,0.06);
    --glass: rgba(52,21,15,0.34);
    --glass-strong: rgba(21,12,12,0.62);
    --blur: blur(14px) saturate(1.15);

    --font: {FONT};
    --mono: {MONO};

    --text-caption: 12px;
    --text-body-sm: 16px;
    --text-body: 18px;
    --text-subheading: 39px;
    --text-subheading-lg: 45px;
    --text-heading-sm: 54px;
    --text-heading: 78px;
    --text-heading-lg: 94px;
    --text-display: 225px;

    --section-gap: 46px;
    --card-padding: 34px;
    --element-gap: 14px;
    --spacing-8: 8px; --spacing-12: 12px; --spacing-28: 28px; --spacing-40: 40px;
    --spacing-48: 48px; --spacing-64: 64px; --spacing-68: 68px; --spacing-152: 152px;

    --radius-full: 75px;
    --radius-cards: 0px;
    --radius-inputs: 0px;

    --ease: cubic-bezier(0.19, 1, 0.22, 1);
    --t: 400ms ease;
    --slide: 800ms var(--ease);
}}

/* light and regular weights only */
.stApp *, .stApp b, .stApp strong, .stApp th,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6 {{
    font-weight: 400 !important;
}}
.stApp p, .stApp li, table.sheet td, .intro p {{ font-weight: 300 !important; }}

/* ---------- ground: balsamico with a slow liquid glow (after monopo) ---------- */
.stApp {{ background: var(--bal); color: var(--cha); }}
.stApp::before {{
    content: ""; position: fixed; inset: -20vmax; z-index: 0; pointer-events: none;
    background:
        radial-gradient(38vmax 30vmax at 18% 28%, rgba(211,152,88,0.20), transparent 62%),
        radial-gradient(34vmax 28vmax at 82% 18%, rgba(133,67,30,0.30), transparent 60%),
        radial-gradient(44vmax 32vmax at 70% 82%, rgba(234,206,170,0.08), transparent 64%),
        radial-gradient(40vmax 36vmax at 24% 86%, rgba(133,67,30,0.22), transparent 60%);
    filter: blur(40px);
    animation: liquid 38s ease-in-out infinite alternate;
}}
.stApp::after {{
    content: ""; position: fixed; inset: 0; z-index: 0; pointer-events: none; opacity: .07;
    background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url(%23n)' opacity='.9'/></svg>");
}}
@keyframes liquid {{
    0%   {{ transform: translate3d(0, 0, 0) rotate(0deg) scale(1); }}
    33%  {{ transform: translate3d(4vmax, -3vmax, 0) rotate(8deg) scale(1.06); }}
    66%  {{ transform: translate3d(-3vmax, 4vmax, 0) rotate(-6deg) scale(0.97); }}
    100% {{ transform: translate3d(2vmax, 2vmax, 0) rotate(4deg) scale(1.04); }}
}}
[data-testid="stAppViewContainer"], [data-testid="stMain"] {{ background: transparent; position: relative; z-index: 1; }}
header[data-testid="stHeader"], [data-testid="stToolbar"] {{ display: none; }}
[data-testid="stMainBlockContainer"] {{
    max-width: 1120px; padding-top: 0; padding-bottom: var(--spacing-64);
}}
.stApp, .stApp p, .stApp li, .stApp input, .stApp button, .stApp textarea,
h1, h2, h3, h4 {{ font-family: var(--font); }}
h1, h2, h3, h4 {{ color: var(--cha); letter-spacing: 0; }}
.stApp p {{ color: var(--cha); }}

[data-testid="stIconMaterial"] {{
    font-family: "Material Symbols Rounded" !important;
    font-style: normal !important; letter-spacing: normal !important;
    text-transform: none !important;
    -webkit-font-feature-settings: "liga" !important; font-feature-settings: "liga" !important;
}}

/* ---------- navbar: fixed frosted bar (after Alt Carbon) ---------- */
.st-key-navbar {{
    position: fixed; top: 18px; left: 50%; transform: translateX(-50%);
    width: min(1120px, calc(100vw - 32px)); z-index: 999990;
    padding: 6px 8px 6px 26px;
    background: linear-gradient(180deg, rgba(52,21,15,0.62), rgba(21,12,12,0.46));
    -webkit-backdrop-filter: blur(10px) saturate(1.2); backdrop-filter: blur(10px) saturate(1.2);
    border: 1px solid var(--line); border-radius: var(--radius-full);
}}
.st-key-navbar [data-testid="stHorizontalBlock"] {{ align-items: center; gap: var(--element-gap); flex-wrap: nowrap; }}
.st-key-navbar [data-testid="stColumn"] {{ min-width: 0; }}
.st-key-navbar [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.st-key-navbar .brand {{ font: 400 17px/1 var(--font); color: var(--cha); white-space: nowrap; }}
.st-key-navbar div[data-testid="stRadio"] {{ display: flex; justify-content: center; }}
.st-key-navbar div[data-testid="stRadio"] > div[role="radiogroup"] {{ border: none; background: transparent; padding: 2px; }}
.st-key-navbar .navlink {{ display: flex; justify-content: flex-end; }}
a.sitelink {{
    display: inline-flex; align-items: center; height: 36px; padding: 0 18px;
    border: 1px solid var(--line); border-radius: var(--radius-full);
    font: 400 13px/1 var(--font); color: var(--cha); text-decoration: none; white-space: nowrap;
    transition: border-color var(--t), color var(--t), background var(--t);
}}
a.sitelink:hover {{ border-color: var(--whi); color: var(--bal); background: var(--whi); }}

/* ---------- landing: stadium at night that opens into the site ---------- */
.landing {{
    position: relative; width: 100vw; height: 100vh; min-height: 560px;
    margin: -32px 0 0 calc(50% - 50vw);
    overflow: clip;
    -webkit-mask-image: linear-gradient(180deg, #000 72%, transparent 100%);
    mask-image: linear-gradient(180deg, #000 72%, transparent 100%); display: flex; align-items: center; justify-content: center;
}}
.landing .bgimg {{
    position: absolute; inset: 0;
    background: url('app/static/stadium.jpg') center 60% / cover no-repeat;
    transform-origin: 50% 70%;
}}
.landing .shade {{
    position: absolute; inset: 0;
    background: linear-gradient(180deg, rgba(21,12,12,0.45) 0%, rgba(21,12,12,0.10) 40%, rgba(21,12,12,0.55) 100%);
}}
.landing .title {{
    position: relative; text-align: center;
    font: 300 clamp(64px, 13vw, var(--text-display))/0.9 var(--font) !important;
    letter-spacing: -0.02em; color: var(--cha);
}}
.landing .badge {{
    position: absolute; left: 34px; bottom: 34px; width: 104px; height: 104px;
    animation: spin 18s linear infinite;
}}
.landing .badge text {{ font: 300 8.5px var(--mono); fill: var(--cha); }}
@keyframes spin {{ to {{ transform: rotate(360deg); }} }}

/* ---------- intro under the landing ---------- */
.intro {{ padding: var(--section-gap) 0 var(--spacing-28); }}
.intro p {{
    font: 300 clamp(22px, 2.3vw, 30px)/1.45 var(--font) !important;
    color: var(--cha); max-width: 30em; margin: 0 0 var(--spacing-40);
}}
details.howto {{ margin: 0 0 var(--spacing-28); }}
details.howto summary {{
    list-style: none; cursor: pointer; display: inline-flex; align-items: center; gap: 12px;
    padding: 11px 33px; border: 1px solid var(--line); border-radius: var(--radius-full);
    font: 400 var(--text-body-sm)/1 var(--font); color: var(--cha);
    transition: border-color var(--t), background var(--t), color var(--t);
}}
details.howto summary::-webkit-details-marker {{ display: none; }}
details.howto summary::after {{ content: "+"; font: 300 18px/1 var(--mono); color: var(--whi); }}
details.howto[open] summary::after {{ content: "–"; }}
details.howto summary:hover {{ border-color: var(--whi); }}
details.howto ol {{
    margin: var(--spacing-28) 0 0; padding: var(--card-padding) var(--card-padding) var(--card-padding) 64px;
    background: var(--glass); -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
    border: 1px solid var(--line); max-width: 760px;
    animation: unfold 800ms var(--ease) both;
}}
details.howto li {{
    font: 300 var(--text-body-sm)/1.6 var(--font) !important; color: var(--cha);
    margin: 0 0 var(--element-gap); padding-left: 6px;
}}
details.howto li::marker {{ font-family: var(--mono); color: var(--whi); }}
details.howto li span {{ color: var(--mut); }}
@keyframes unfold {{ from {{ opacity: 0; transform: translateY(-8px); }} to {{ opacity: 1; transform: none; }} }}

/* ---------- segmented controls (every radio): pills ---------- */
div[data-testid="stRadio"] > div[role="radiogroup"] {{
    position: relative;
    display: inline-grid; grid-auto-flow: column; grid-auto-columns: 1fr;
    gap: 0; padding: 4px;
    border: 1px solid var(--line); border-radius: var(--radius-full);
    background: var(--glass); -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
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
    background: var(--whi); border-radius: var(--radius-full);
    transform: translateX(calc(var(--seg-i) * 100%));
    transition: transform var(--slide);
}}
div[data-testid="stRadio"] [role="radiogroup"] > * {{
    position: relative; z-index: 1; margin: 0;
    display: flex; align-items: stretch; justify-content: stretch;
}}
div[data-testid="stRadio"] [role="radiogroup"] label {{
    flex: 1; margin: 0 !important;
    display: flex; align-items: center; justify-content: center;
    padding: 10px 20px; min-height: 38px;
    border-radius: var(--radius-full); background: transparent; cursor: pointer;
}}
div[data-testid="stRadio"] [role="radiogroup"] label > div {{ display: flex; align-items: center; gap: 0; }}
div[data-testid="stRadio"] [role="radiogroup"] label div:not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])) {{
    display: none !important;
}}
div[data-testid="stRadio"] [role="radiogroup"] label p {{
    font: 400 13px/1 var(--font) !important;
    color: var(--mut) !important; white-space: nowrap;
    transition: color var(--t);
}}
div[data-testid="stRadio"] [role="radiogroup"] label:hover p {{ color: var(--cha) !important; }}
div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) p {{ color: var(--bal) !important; }}

/* ---------- tabs: pills ---------- */
div[data-testid="stTabs"] [role="tablist"] {{
    display: inline-flex; width: fit-content; gap: 0; padding: 4px;
    border: 1px solid var(--line) !important; border-radius: var(--radius-full);
    background: var(--glass); -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
}}
div[data-testid="stTabs"] [role="tab"] {{
    padding: 9px 20px; border-radius: var(--radius-full); background: transparent;
    color: var(--mut); font: 400 13px/1 var(--font);
    transition: color var(--t), background var(--slide);
}}
div[data-testid="stTabs"] [role="tab"] p {{ font: inherit !important; color: inherit !important; }}
div[data-testid="stTabs"] [role="tab"]:hover {{ color: var(--cha); }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ background: var(--whi); color: var(--bal); }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"],
div[data-testid="stTabs"] [data-baseweb="tab-border"] {{ display: none; }}

/* ---------- labels + inputs: square, glass ---------- */
label, div[data-testid="stWidgetLabel"] p {{
    font: 400 var(--text-caption)/1.5 var(--font) !important; color: var(--mut) !important;
}}
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-baseweb="select"] > div {{
    background: var(--glass) !important;
    -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
    border: 1px solid var(--line) !important;
    border-radius: var(--radius-inputs) !important;
    color: var(--cha) !important;
    font-size: 14px; min-height: 42px;
    transition: border-color var(--t);
}}
div[data-testid="stNumberInput"] > div {{ border-radius: var(--radius-inputs); }}
div[data-testid="stNumberInput"] input {{ font-family: var(--mono) !important; font-weight: 300 !important; }}
div[data-testid="stNumberInput"] button {{ background: var(--glass) !important; color: var(--mut) !important; border-radius: 0 !important; }}
div[data-baseweb="select"] > div:hover, div[data-testid="stTextInput"] input:hover {{ border-color: var(--hon) !important; }}
div[data-baseweb="select"] span, div[data-baseweb="select"] div {{ color: var(--cha) !important; }}
input::placeholder {{ color: var(--dim) !important; }}
div[data-baseweb="popover"], div[data-baseweb="menu"], ul[role="listbox"] {{
    background: rgba(21,12,12,0.92) !important;
    -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
    border: 1px solid var(--line) !important; border-radius: 0 !important;
    box-shadow: none !important;
}}
li[role="option"], div[role="option"] {{ color: var(--cha) !important; background: transparent !important; }}
li[role="option"]:hover, div[role="option"]:hover, li[aria-selected="true"] {{ background: rgba(211,152,88,0.14) !important; }}
[data-baseweb="tag"] {{
    background: transparent !important;
    border: 1px solid var(--hon) !important; border-radius: var(--radius-full) !important;
}}
[data-baseweb="tag"] span, [data-baseweb="tag"] div {{ color: var(--cha) !important; font-size: 13px; }}
[data-baseweb="tag"] svg {{ fill: var(--mut) !important; }}
input:disabled {{ -webkit-text-fill-color: var(--mut) !important; }}

/* ---------- buttons: ghost pills ---------- */
div[data-testid="stButton"] button, div[data-testid="stDownloadButton"] button {{
    background: transparent; border: 1px solid var(--line);
    border-radius: var(--radius-full); min-height: 44px; padding: 11px 33px;
    color: var(--cha); font: 400 14px/1 var(--font);
    transition: border-color var(--t), background var(--t), color var(--t);
    box-shadow: none;
}}
div[data-testid="stButton"] button p, div[data-testid="stDownloadButton"] button p {{ font: inherit !important; }}
div[data-testid="stButton"] button:hover, div[data-testid="stDownloadButton"] button:hover {{
    border-color: var(--whi); color: var(--whi); background: transparent;
}}
div[data-testid="stButton"] button[kind="primary"] {{
    background: var(--whi); border-color: var(--whi); color: var(--bal); min-height: 52px;
    font-size: var(--text-body-sm);
}}
div[data-testid="stButton"] button[kind="primary"]:hover {{
    background: var(--cha); border-color: var(--cha); color: var(--bal);
}}
div[data-testid="stButton"] button:disabled {{
    background: transparent; border-color: var(--line); color: var(--dim);
}}

/* ---------- metrics: numbers in mono ---------- */
div[data-testid="stMetric"] {{ background: transparent; padding: var(--spacing-8) 0; }}
div[data-testid="stMetric"] [data-testid="stMetricLabel"] p {{
    font: 400 var(--text-caption)/1.4 var(--font) !important; color: var(--mut) !important;
}}
div[data-testid="stMetric"] [data-testid="stMetricValue"],
div[data-testid="stMetric"] [data-testid="stMetricValue"] div {{
    color: var(--cha) !important; font-family: var(--mono) !important; font-weight: 300 !important;
    font-size: 36px !important; letter-spacing: -0.02em;
}}

/* ---------- expander, editor, slider, alerts: frosted, square ---------- */
[data-testid="stExpander"] {{
    background: var(--glass); -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
    border: 1px solid var(--line) !important; border-radius: var(--radius-cards) !important;
    overflow: hidden;
}}
[data-testid="stExpander"] summary {{ padding: var(--element-gap) 20px; }}
[data-testid="stExpander"] summary p {{ font: 400 15px/1.4 var(--font) !important; color: var(--cha) !important; }}
[data-testid="stExpander"] summary:hover p {{ color: var(--whi) !important; }}
[data-testid="stExpander"] summary span[data-testid="stIconMaterial"] {{
    font-size: 0 !important; width: 1rem; height: 1rem;
    display: inline-flex; align-items: center; justify-content: center; flex: none;
}}
[data-testid="stExpander"] summary span[data-testid="stIconMaterial"]::after {{
    content: "+"; font: 300 16px/1 var(--mono); color: var(--whi);
}}
[data-testid="stExpander"] details[open] summary span[data-testid="stIconMaterial"]::after {{ content: "–"; }}
[data-testid="stDataFrame"], [data-testid="stDataEditor"] {{
    border: 1px solid var(--line); border-radius: 0; overflow: hidden;
}}
div[data-testid="stSlider"] [role="slider"] {{ background: var(--whi); box-shadow: none; }}
div[data-testid="stSlider"] [data-testid="stSliderThumbValue"] {{ color: var(--whi) !important; font-family: var(--mono) !important; font-weight: 300 !important; }}
div[data-testid="stSlider"] [data-testid="stSliderTickBarMin"],
div[data-testid="stSlider"] [data-testid="stSliderTickBarMax"] {{ color: var(--dim) !important; font-family: var(--mono) !important; }}
div[data-testid="stAlert"] {{
    background: var(--glass) !important; border: none;
    border-left: 2px solid var(--whi); border-radius: 0;
}}
div[data-testid="stAlert"] p {{ color: var(--cha) !important; font-size: 14px; }}
div[data-testid="stCaptionContainer"] p {{ color: var(--mut) !important; font-size: 13px !important; }}
[data-testid="stMarkdownContainer"] h4 {{
    font: 400 var(--text-caption)/1.4 var(--font); color: var(--mut);
    padding: var(--element-gap) 0 var(--spacing-8);
}}
[data-testid="stSpinner"] p {{ color: var(--whi) !important; }}
div[data-testid="stProgress"] > div > div > div {{ background: var(--whi) !important; }}
iframe {{ border-radius: 0 !important; }}

.empty {{
    padding: var(--spacing-152) 0 var(--spacing-68);
    font: 300 var(--text-subheading)/1.2 var(--font); color: var(--mut);
}}
.page-top {{ height: 108px; }}

/* ---------- sections ---------- */
.sect {{ padding: calc(var(--section-gap) * 1.6) 0 var(--element-gap); }}
.sect h2 {{
    margin: 0; font: 300 var(--text-subheading)/1.19 var(--font) !important;
    letter-spacing: -0.01em; color: var(--cha);
}}
.lineup-meta {{ font: 300 13px/1.6 var(--font); color: var(--mut); padding: var(--spacing-8) 0 var(--element-gap); }}

/* ---------- tables: frosted, square, numbers in mono ---------- */
.sheetwrap {{
    width: 100%; max-height: 520px; overflow: auto;
    margin: var(--spacing-8) 0 var(--spacing-28);
    background: var(--glass); -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
    border: 1px solid var(--line); border-radius: 0;
    scrollbar-width: thin; scrollbar-color: var(--hon) transparent;
}}
table.sheet {{ width: 100%; border-collapse: collapse; }}
table.sheet th {{
    position: sticky; top: 0; z-index: 1;
    background: rgba(28,14,12,0.96); color: var(--mut);
    font: 400 var(--text-caption)/1.5 var(--font);
    text-align: left; padding: 12px 16px;
    border-bottom: 1px solid var(--line); white-space: nowrap;
}}
table.sheet td {{
    font: 300 13.5px/1.5 var(--mono); letter-spacing: -0.01em;
    color: var(--cha); padding: 10px 16px;
    border-bottom: 1px solid var(--line-soft); white-space: nowrap;
}}
table.sheet tr:hover td {{ background: rgba(211,152,88,0.07); }}

/* ---------- result ---------- */
.verdict {{ display: flex; align-items: flex-end; gap: var(--spacing-28); flex-wrap: wrap; padding: 12px 0; }}
.verdict .vk {{ font: 400 var(--text-caption)/2 var(--font); color: var(--mut); }}
.verdict .vh {{ font: 300 var(--text-subheading)/1.19 var(--font); color: var(--cha); }}
.verdict .vh em {{ font-style: normal; color: var(--whi); }}
.verdict .vp {{ font: 300 var(--text-heading-sm)/1 var(--mono); letter-spacing: -0.03em; color: var(--whi); }}
.verdict .vp small {{ font: 400 14px/1 var(--font); color: var(--mut); margin-right: 12px; letter-spacing: 0; }}
.tug {{ margin: var(--spacing-8) 0 var(--spacing-28); }}
.tugbar {{ display: flex; height: 3px; overflow: hidden; background: var(--glass); }}
.tugbar .a {{ background: var(--whi); }}
.tugbar .t {{ background: var(--hon); }}
.tugbar .b {{ background: var(--cha); }}
.tugbar div {{ transition: width var(--slide); }}
.tuglbl {{
    display: flex; justify-content: space-between; gap: 10px;
    font: 300 13px/1 var(--mono); color: var(--mut); padding-top: 10px;
}}
.inn-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px; padding: var(--spacing-28) 0 var(--spacing-8); }}
.inn-head h3 {{ margin: 0; font: 300 28px/1.15 var(--font); color: var(--cha); }}
.inn-head .sc {{ font: 300 14px/1.6 var(--mono); color: var(--whi); white-space: nowrap; }}

/* ---------- model page: frosted square cards ---------- */
.mcard {{
    background: var(--glass); -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur);
    border: 1px solid var(--line); border-radius: 0;
    padding: var(--card-padding); margin-top: var(--spacing-40);
}}
.mcard h3 {{ margin: 0 0 var(--spacing-28); font: 300 30px/1.15 var(--font); color: var(--whi); }}
.factgrid {{ display: grid; grid-template-columns: 1fr auto; gap: var(--element-gap) 20px; }}
.factgrid span:nth-child(odd) {{ font: 400 var(--text-caption)/1.6 var(--font); color: var(--mut); align-self: center; }}
.factgrid span:nth-child(even) {{ text-align: right; font: 300 15px/1.4 var(--mono); color: var(--cha); }}

/* ---------- footer ---------- */
.footer {{
    margin-top: var(--spacing-152); padding-top: var(--spacing-28);
    border-top: 1px solid var(--line);
    display: flex; align-items: center; gap: var(--element-gap);
    font: 300 13px/1 var(--font); color: var(--mut);
}}
.footer span {{ margin-right: auto; }}
.footer a.applogo {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 36px; height: 36px; border-radius: var(--radius-full);
    border: 1px solid var(--line); opacity: .8;
    transition: border-color var(--t), opacity var(--t);
}}
.footer a.applogo:hover {{ border-color: var(--whi); opacity: 1; }}
.footer a.applogo img {{ width: 15px; height: 15px; display: block; }}

/* ---------- motion: slow, gliding; off for reduced motion ---------- */
@supports (animation-timeline: view()) {{
    .landing .bgimg {{
        animation: open-up linear both; animation-timeline: view(); animation-range: exit 0% exit 100%;
    }}
    .landing .title {{
        animation: lift-away linear both; animation-timeline: view(); animation-range: exit 0% exit 80%;
    }}
    .sect, .verdict, .inn-head, .mcard, .intro, div[data-testid="stMetric"] {{
        animation: rise-in linear both; animation-timeline: view(); animation-range: entry 0% entry 60%;
    }}
}}
@keyframes open-up {{
    from {{ transform: scale(1); opacity: 1; filter: blur(0); }}
    to   {{ transform: scale(1.35); opacity: 0; filter: blur(6px); }}
}}
@keyframes lift-away {{
    from {{ transform: none; opacity: 1; letter-spacing: -0.02em; }}
    to   {{ transform: translateY(-18vh); opacity: 0; letter-spacing: 0.04em; }}
}}
@keyframes rise-in {{
    from {{ opacity: 0; transform: translateY(18px); }}
    to   {{ opacity: 1; transform: none; }}
}}
@media (prefers-reduced-motion: reduce) {{
    .stApp::before, .landing .badge, .landing .bgimg, .landing .title,
    .sect, .verdict, .inn-head, .mcard, .intro, div[data-testid="stMetric"] {{ animation: none !important; }}
}}

@media (max-width: 760px) {{
    .st-key-navbar {{ top: 10px; padding: 6px 8px; width: calc(100vw - 16px); border-radius: 24px; }}
    .st-key-navbar .brand, .st-key-navbar .navlink {{ display: none; }}
    .st-key-navbar [data-testid="stColumn"]:has(.brand), .st-key-navbar [data-testid="stColumn"]:has(.navlink) {{ display: none; }}
    .landing .bgimg {{ background-image: url('app/static/stadium_tall.jpg'); }}
    .landing .badge {{ left: 18px; bottom: 18px; width: 80px; height: 80px; }}
    .intro p {{ font-size: 21px !important; }}
    details.howto ol {{ padding: 22px 22px 22px 44px; }}
    .sect {{ padding-top: var(--section-gap); }}
    .sect h2 {{ font-size: 30px !important; }}
    .verdict .vh {{ font-size: 28px; }}
    .verdict .vp {{ font-size: 40px; }}
    .mcard {{ padding: var(--spacing-28) 20px; }}
    .page-top {{ height: 84px; }}
    div[data-testid="stMetric"] [data-testid="stMetricValue"],
    div[data-testid="stMetric"] [data-testid="stMetricValue"] div {{ font-size: 28px !important; }}
    div[data-testid="stRadio"] > div[role="radiogroup"] {{ width: 100%; }}
    div[data-testid="stRadio"] [role="radiogroup"] label {{ padding: 10px 4px; min-height: 40px; }}
    div[data-testid="stRadio"] [role="radiogroup"] label p {{ font-size: 11px !important; }}
    div[data-testid="stTabs"] [role="tab"] {{ padding: 9px 12px; font-size: 11px; }}
}}
</style>
"""
