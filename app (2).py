
import streamlit as st
import requests
import pandas as pd
import csv
import io
import math
import unicodedata
from pathlib import Path
from datetime import date, timedelta

# =========================================================
# ODDS INTELLIGENCE V7 - LOCAL / PRIVATE
# API-Football + Historical CSV Intelligence
# =========================================================

API_BASE = "https://v3.football.api-sports.io"
TIMEZONE = "Africa/Casablanca"

st.set_page_config(page_title="ODDS INTELLIGENCE V7", page_icon="⚽", layout="wide")
st.title("⚽ ODDS INTELLIGENCE V7")
st.caption("Private local version • API-Football + Historical CSV intelligence")

DEFAULTS = {
    "api_key": "",
    "fixtures": [],
    "historical_data": pd.DataFrame(),
    "selected_fixture_id": None,
    "selected_odds": None,
    "odds_checked_fixture": None,
    "odds_error": None,
    "selected_match_date": date.today(),
    "last_stats": None,
}

for key, value in DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = value


# =========================================================
# 1. API FUNCTIONS
# =========================================================

def api_get(endpoint, params=None):
    key = st.session_state.get("api_key", "").strip()

    if not key:
        raise RuntimeError("Entre d'abord ta clé API dans la barre latérale.")

    try:
        response = requests.get(
            f"{API_BASE}/{endpoint.lstrip('/')}",
            headers={"x-apisports-key": key},
            params=params or {},
            timeout=30
        )

        response.raise_for_status()
        payload = response.json()

    except requests.exceptions.Timeout:
        raise RuntimeError("Le serveur API ne répond pas. Réessaie.")

    except requests.exceptions.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else "?"
        body = exc.response.text[:400] if exc.response is not None else str(exc)
        raise RuntimeError(f"Erreur HTTP {code}: {body}")

    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"Erreur réseau : {exc}")

    except ValueError:
        raise RuntimeError("La réponse API n'est pas un JSON valide.")

    if not isinstance(payload, dict):
        raise RuntimeError("Format de réponse API inattendu.")

    errors = payload.get("errors")

    if errors:
        raise RuntimeError(str(errors))

    return payload.get("response", [])


def show_api_error(err):
    message = str(err)
    low = message.lower()

    if "free plans do not have access" in low:
        st.warning("Cette fonction n'est pas accessible avec ton abonnement API.")

    elif "rate limit" in low or "requests limit" in low:
        st.warning("Limite de requêtes API atteinte.")

    elif "access denied" in low or "unauthorized" in low:
        st.warning("Accès refusé. Vérifie ta clé API et ton abonnement.")

    else:
        st.error(f"Erreur API : {message}")


def free_plan_message(err):
    show_api_error(err)


def normalize_name(value):
    value = str(value or "").strip().casefold()
    value = unicodedata.normalize("NFKD", value)

    return "".join(
        c for c in value
        if not unicodedata.combining(c)
    )


def fixture_label(item):
    fixture = item.get("fixture", {})
    teams = item.get("teams", {})
    league = item.get("league", {})

    when = fixture.get("date", "")[:16].replace("T", " ")
    home = teams.get("home", {}).get("name", "Domicile")
    away = teams.get("away", {}).get("name", "Extérieur")

    return f"{when} | {home} - {away} | {league.get('name', '')}"


# =========================================================
# 2. ODDS INTELLIGENCE
# =========================================================

def parse_odd(value):
    try:
        number = float(str(value).replace(",", "."))

        if math.isfinite(number) and number > 1:
            return number

        return None

    except (TypeError, ValueError):
        return None


def extract_match_odds(api_data):
    """
    Correct API-Football structure:
    response[]
        -> bookmakers[]
            -> bets[]
                -> values[]

    Extracts Home / Draw / Away.
    """

    if not isinstance(api_data, list):
        return None

    market_names = {
        "match winner",
        "1x2",
        "fulltime result",
        "full time result",
        "match result"
    }

    for fixture_data in api_data:

        if not isinstance(fixture_data, dict):
            continue

        bookmakers = fixture_data.get("bookmakers", [])

        for bookmaker in bookmakers:

            for bet in bookmaker.get("bets", []):

                market = normalize_name(bet.get("name", ""))

                if (
                    market not in market_names
                    and not ("match" in market and "winner" in market)
                ):
                    continue

                values = {}

                for item in bet.get("values", []):

                    label = normalize_name(item.get("value", ""))
                    odd = parse_odd(item.get("odd"))

                    if odd is None:
                        continue

                    if label in {"home", "1", "team 1"}:
                        values["home"] = odd

                    elif label in {"draw", "x", "tie"}:
                        values["draw"] = odd

                    elif label in {"away", "2", "team 2"}:
                        values["away"] = odd

                if all(k in values for k in ("home", "draw", "away")):

                    return {
                        **values,
                        "bookmaker": bookmaker.get("name", "Bookmaker"),
                        "market": bet.get("name", "Match Winner"),
                    }

    return None


def calculate_probabilities(home, draw, away):

    odds = [
        parse_odd(home),
        parse_odd(draw),
        parse_odd(away)
    ]

    if any(x is None for x in odds):
        return None

    implied = [1 / x for x in odds]
    total = sum(implied)

    if total <= 0:
        return None

    return [x / total for x in implied]


def automatic_odds(fixture_id):

    errors = []

    for endpoint in ("odds", "odds/live"):

        try:

            response = api_get(
                endpoint,
                {"fixture": fixture_id}
            )

            extracted = extract_match_odds(response)

            if extracted:

                extracted["source"] = f"API-Football ({endpoint})"

                return extracted, None, len(response)

            errors.append(
                f"{endpoint}: aucune cote 1X2 trouvée ({len(response)} résultat(s))."
            )

        except Exception as exc:

            errors.append(f"{endpoint}: {exc}")

    return None, " | ".join(errors), 0


def display_probabilities(home, draw, away):

    probs = calculate_probabilities(home, draw, away)

    if probs is None:
        st.warning("Cotes invalides ou incomplètes.")
        return

    c1, c2, c3 = st.columns(3)

    c1.metric("Probabilité 1", f"{probs[0] * 100:.1f}%")
    c2.metric("Probabilité X", f"{probs[1] * 100:.1f}%")
    c3.metric("Probabilité 2", f"{probs[2] * 100:.1f}%")

    st.caption(
        "Probabilités implicites normalisées : "
        "marge bookmaker retirée mathématiquement."
    )


# =========================================================
# 3. LOCAL CSV DATABASE
# =========================================================

def find_data_folder():

    candidates = [
        Path(__file__).resolve().parent / "football_data",
        Path.home() / "Desktop" / "football_data",
        Path.home() / "Bureau" / "football_data",
    ]

    for folder in candidates:

        if folder.exists() and folder.is_dir():
            return folder

    return None


def read_csv_file(file_path):

    for encoding in ("utf-8-sig", "cp1252", "latin1"):

        try:

            content = file_path.read_text(encoding=encoding)

            try:
                separator = csv.Sniffer().sniff(
                    content[:5000],
                    delimiters=",;\t"
                ).delimiter

            except csv.Error:
                separator = ","

            df = pd.read_csv(
                io.StringIO(content),
                sep=separator,
                on_bad_lines="skip"
            )

            df.columns = [str(c).strip() for c in df.columns]

            if len(df.columns) > 3:
                return df

        except Exception:
            continue

    return pd.DataFrame()


def load_historical_data(folder):

    frames = []
    loaded = []
    ignored = []

    for file_path in Path(folder).glob("*.csv"):

        df = read_csv_file(file_path)

        required = [
            "Date",
            "HomeTeam",
            "AwayTeam",
            "FTHG",
            "FTAG"
        ]

        if df.empty or not all(c in df.columns for c in required):

            ignored.append(file_path.name)
            continue

        df["SourceFile"] = file_path.name

        frames.append(df)
        loaded.append(file_path.name)

    if not frames:
        return pd.DataFrame(), loaded, ignored

    result = pd.concat(frames, ignore_index=True)

    # More tolerant date conversion
    result["Date"] = pd.to_datetime(
        result["Date"],
        dayfirst=True,
        errors="coerce",
        format="mixed"
    )

    numeric = [
        "FTHG", "FTAG", "HTHG", "HTAG",
        "AvgH", "AvgD", "AvgA",
        "B365H", "B365D", "B365A",
        "B365CH", "B365CD", "B365CA",
        "AvgCH", "AvgCD", "AvgCA",
        "HC", "AC", "HY", "AY", "HR", "AR"
    ]

    for col in numeric:

        if col in result.columns:

            result[col] = pd.to_numeric(
                result[col],
                errors="coerce"
            )

    result = result.dropna(
        subset=[
            "Date",
            "HomeTeam",
            "AwayTeam",
            "FTHG",
            "FTAG"
        ]
    )

    result = result.drop_duplicates(
        subset=[
            "Date",
            "HomeTeam",
            "AwayTeam",
            "FTHG",
            "FTAG"
        ]
    )

    result = result.sort_values("Date").reset_index(drop=True)

    return result, loaded, ignored


# =========================================================
# 4. HISTORICAL ODDS COMPARISON
# =========================================================

def get_odds_columns(df):

    possibilities = [
        ("AvgH", "AvgD", "AvgA"),
        ("B365H", "B365D", "B365A"),
        ("B365CH", "B365CD", "B365CA"),
        ("AvgCH", "AvgCD", "AvgCA")
    ]

    for cols in possibilities:

        if all(c in df.columns for c in cols):

            usable = df[list(cols)].apply(
                pd.to_numeric,
                errors="coerce"
            ).dropna()

            if not usable.empty:
                return cols

    return None


def find_similar_matches(
    historical,
    home_odds,
    draw_odds,
    away_odds,
    selected_date,
    count=5
):

    cols = get_odds_columns(historical)

    target = calculate_probabilities(
        home_odds,
        draw_odds,
        away_odds
    )

    if cols is None or target is None:
        return pd.DataFrame()

    data = historical[
        historical["Date"] < pd.Timestamp(selected_date)
    ].copy()

    for col in cols:

        data[col] = pd.to_numeric(
            data[col],
            errors="coerce"
        )

    data = data.dropna(subset=list(cols))

    h, d, a = cols

    def distance(row):

        probs = calculate_probabilities(
            row[h],
            row[d],
            row[a]
        )

        if probs is None:
            return float("nan")

        return math.sqrt(
            sum(
                (probs[i] - target[i]) ** 2
                for i in range(3)
            )
        )

    data["Distance"] = data.apply(distance, axis=1)

    return (
        data.dropna(subset=["Distance"])
        .sort_values("Distance")
        .head(count)
    )


def show_similar_matches(
    historical,
    home_odds,
    draw_odds,
    away_odds,
    selected_date
):

    st.subheader(
        "Les 5 matchs historiques les plus proches des cotes"
    )

    similar = find_similar_matches(
        historical,
        home_odds,
        draw_odds,
        away_odds,
        selected_date,
        5
    )

    if similar.empty:

        st.info(
            "Pas assez de données de cotes historiques comparables dans le CSV."
        )

        return

    cols = [
        "Date",
        "HomeTeam",
        "AwayTeam",
        "FTHG",
        "FTAG"
    ]

    if "HTHG" in similar.columns and "HTAG" in similar.columns:
        cols += ["HTHG", "HTAG"]

    cols += ["Distance"]

    st.dataframe(
        similar[cols],
        use_container_width=True,
        hide_index=True
    )

    st.caption(
        "Les matchs sont classés par proximité des probabilités 1X2."
    )

    outcomes = pd.Series([
        "1" if r.FTHG > r.FTAG
        else "X" if r.FTHG == r.FTAG
        else "2"
        for r in similar.itertuples()
    ]).value_counts()

    a, b, c = st.columns(3)

    a.metric("Victoire domicile", int(outcomes.get("1", 0)))
    b.metric("Nul", int(outcomes.get("X", 0)))
    c.metric("Victoire extérieur", int(outcomes.get("2", 0)))

    score_counts = (
        similar.assign(
            Score=(
                similar["FTHG"].astype(int).astype(str)
                + " - "
                + similar["FTAG"].astype(int).astype(str)
            )
        )["Score"]
        .value_counts()
        .rename_axis("Score")
        .reset_index(name="Occurrences")
    )

    st.subheader("Scores exacts observés")

    score_counts["Fréquence dans l'échantillon"] = (
        score_counts["Occurrences"] / len(similar) * 100
    ).round(1).astype(str) + "%"

    st.dataframe(
        score_counts,
        use_container_width=True,
        hide_index=True
    )

    if "HTHG" in similar.columns and "HTAG" in similar.columns:

        ht = similar.dropna(subset=["HTHG", "HTAG"])

        if not ht.empty:

            st.subheader("Scores à la mi-temps")

            ht_counts = (
                ht.assign(
                    Score=(
                        ht["HTHG"].astype(int).astype(str)
                        + " - "
                        + ht["HTAG"].astype(int).astype(str)
                    )
                )["Score"]
                .value_counts()
                .rename_axis("Score MT")
                .reset_index(name="Occurrences")
            )

            st.dataframe(
                ht_counts,
                use_container_width=True,
                hide_index=True
            )

    st.warning(
        "Échantillon limité : fréquences descriptives, pas des probabilités garanties."
    )


# =========================================================
# 5. GOAL MODEL - POISSON
# =========================================================

def team_goal_profile(
    df,
    team,
    selected_date,
    last_n=10
):

    if df.empty:
        return None

    name = normalize_name(team)

    home_mask = df["HomeTeam"].map(normalize_name) == name
    away_mask = df["AwayTeam"].map(normalize_name) == name

    games = df[
        (home_mask | away_mask)
        & (df["Date"] < pd.Timestamp(selected_date))
    ].sort_values(
        "Date",
        ascending=False
    ).head(last_n)

    if games.empty:
        return None

    scored = []
    conceded = []

    for row in games.itertuples():

        if normalize_name(row.HomeTeam) == name:

            scored.append(float(row.FTHG))
            conceded.append(float(row.FTAG))

        else:

            scored.append(float(row.FTAG))
            conceded.append(float(row.FTHG))

    return {
        "played": len(games),
        "scored": sum(scored) / len(scored),
        "conceded": sum(conceded) / len(conceded)
    }


def poisson_probability(k, lam):

    if lam < 0:
        return 0

    return (
        math.exp(-lam)
        * (lam ** k)
        / math.factorial(k)
    )


def exact_score_model(
    historical,
    home_name,
    away_name,
    selected_date
):

    hp = team_goal_profile(
        historical,
        home_name,
        selected_date
    )

    ap = team_goal_profile(
        historical,
        away_name,
        selected_date
    )

    if not hp or not ap:
        return None

    home_lambda = max(
        0.15,
        (hp["scored"] + ap["conceded"]) / 2
    )

    away_lambda = max(
        0.15,
        (ap["scored"] + hp["conceded"]) / 2
    )

    scores = []

    # Expanded score range: 0 to 10
    for hg in range(0, 11):

        for ag in range(0, 11):

            prob = (
                poisson_probability(hg, home_lambda)
                * poisson_probability(ag, away_lambda)
            )

            scores.append({
                "Score exact": f"{hg} - {ag}",
                "Estimation modèle": prob * 100,
                "home_goals": hg,
                "away_goals": ag
            })

    scores.sort(
        key=lambda x: x["Estimation modèle"],
        reverse=True
    )

    return hp, ap, home_lambda, away_lambda, scores[:10]


# =========================================================
# 6. RECENT FORM
# =========================================================

def get_local_form(
    historical,
    team_name,
    selected_date
):

    if historical.empty:
        return pd.DataFrame()

    target = normalize_name(team_name)

    hm = historical["HomeTeam"].map(normalize_name)
    am = historical["AwayTeam"].map(normalize_name)

    data = historical[
        ((hm == target) | (am == target))
        & (historical["Date"] < pd.Timestamp(selected_date))
    ]

    return (
        data.sort_values("Date", ascending=False)
        .head(5)
    )


def show_form_rows(data, team_name):

    if data.empty:

        st.info("Aucun match trouvé dans l'archive locale.")
        return

    rows = []
    target = normalize_name(team_name)

    for _, item in data.iterrows():

        hg = int(item["FTHG"])
        ag = int(item["FTAG"])

        is_home = normalize_name(item["HomeTeam"]) == target

        own, opp = (hg, ag) if is_home else (ag, hg)

        result = (
            "V" if own > opp
            else "N" if own == opp
            else "D"
        )

        rows.append({
            "Date": item["Date"].date(),
            "Domicile": item["HomeTeam"],
            "Extérieur": item["AwayTeam"],
            "Score": f"{hg} - {ag}",
            "Résultat équipe": result
        })

    st.dataframe(
        rows,
        use_container_width=True,
        hide_index=True
    )


# =========================================================
# 7. SIDEBAR / API CONFIGURATION
# =========================================================

with st.sidebar:

    st.header("🔑 API Configuration")

    api_input = st.text_input(
        "API-Football Key",
        value=st.session_state.api_key,
        type="password"
    )

    if st.button("Enregistrer la clé"):

        st.session_state.api_key = api_input.strip()

        st.success("Clé enregistrée pour cette session.")

    if st.button("Tester la connexion"):

        st.session_state.api_key = api_input.strip()

        try:

            api_get("status")

            st.success("Connexion API réussie.")

        except Exception as exc:

            show_api_error(exc)

    st.divider()

    st.caption(
        "Version locale privée • La clé reste dans cette session Streamlit."
    )


# =========================================================
# 8. HISTORICAL DATABASE
# =========================================================

st.divider()
st.header("📚 1. Base historique")

folder = find_data_folder()

if folder:

    st.success(f"Dossier détecté : {folder}")

    folder_input = st.text_input(
        "Chemin du dossier CSV",
        value=str(folder)
    )

else:

    st.warning(
        "Dossier football_data non détecté automatiquement."
    )

    folder_input = st.text_input(
        "Chemin du dossier CSV",
        placeholder=r"C:\Users\HP\Desktop\football_data"
    )


if st.button("Charger l'archive historique"):

    if not folder_input.strip() or not Path(folder_input).is_dir():

        st.error("Le dossier indiqué n'existe pas.")

    else:

        with st.spinner("Lecture des fichiers CSV..."):

            data, loaded_files, ignored_files = load_historical_data(
                folder_input.strip()
            )

        st.session_state.historical_data = data

        st.success(
            f"{len(loaded_files)} fichier(s) chargé(s) "
            f"• {len(data)} match(s) disponibles."
        )

        if ignored_files:

            st.warning(
                "Fichiers ignorés : "
                + ", ".join(ignored_files[:15])
            )


historical = st.session_state.historical_data

if not historical.empty:

    c1, c2, c3 = st.columns(3)

    c1.metric("Matchs historiques", len(historical))

    c2.metric(
        "Première date",
        str(historical["Date"].min().date())
    )

    c3.metric(
        "Dernière date",
        str(historical["Date"].max().date())
    )

    if "Div" in historical.columns:

        st.write("Répartition par division :")

        divs = (
            historical["Div"]
            .value_counts()
            .rename_axis("Division")
            .reset_index(name="Matchs")
        )

        st.dataframe(
            divs,
            use_container_width=True,
            hide_index=True
        )


# =========================================================
# 9. FIXTURE SEARCH
# =========================================================

st.divider()
st.header("⚽ 2. Recherche des matchs")

selected_date = st.date_input(
    "Date des matchs",
    value=st.session_state.selected_match_date
)

st.session_state.selected_match_date = selected_date


if st.button("Charger les matchs", type="primary"):

    try:

        with st.spinner("Récupération des matchs..."):

            matches = api_get(
                "fixtures",
                {
                    "date": selected_date.isoformat(),
                    "timezone": TIMEZONE
                }
            )

        st.session_state.fixtures = matches
        st.session_state.selected_fixture_id = None
        st.session_state.selected_odds = None
        st.session_state.odds_checked_fixture = None
        st.session_state.odds_error = None

        st.success(f"{len(matches)} match(s) trouvé(s).")

    except Exception as exc:

        show_api_error(exc)


matches = st.session_state.fixtures


if matches:

    labels = [fixture_label(x) for x in matches]

    chosen_label = st.selectbox(
        "Choisir un match",
        labels
    )

    selected = matches[labels.index(chosen_label)]

    fixture = selected.get("fixture", {})
    teams = selected.get("teams", {})
    league = selected.get("league", {})
    goals = selected.get("goals", {})

    home = teams.get("home", {})
    away = teams.get("away", {})

    home_name = home.get("name", "Domicile")
    away_name = away.get("name", "Extérieur")

    home_id = home.get("id")
    away_id = away.get("id")

    fixture_id = fixture.get("id")

    league_id = league.get("id")
    season = league.get("season")


    # =====================================================
    # 10. AUTOMATIC ODDS LOADING
    # =====================================================

    if st.session_state.selected_fixture_id != fixture_id:

        st.session_state.selected_fixture_id = fixture_id
        st.session_state.selected_odds = None
        st.session_state.odds_checked_fixture = None
        st.session_state.odds_error = None
        st.session_state.last_stats = None


    if (
        st.session_state.odds_checked_fixture != fixture_id
        and st.session_state.api_key.strip()
    ):

        with st.spinner("Recherche automatique des cotes 1X2..."):

            odds_result, odds_error, result_count = automatic_odds(
                fixture_id
            )

        st.session_state.selected_odds = odds_result
        st.session_state.odds_error = odds_error
        st.session_state.odds_checked_fixture = fixture_id


    # =====================================================
    # 11. SELECTED MATCH
    # =====================================================

    st.divider()
    st.header("3. Match sélectionné")

    a, b, c = st.columns(3)

    a.metric("Domicile", home_name)

    score = (
        "À jouer"
        if goals.get("home") is None
        else f"{goals.get('home')} - {goals.get('away')}"
    )

    b.metric("Score", score)

    c.metric("Extérieur", away_name)

    st.caption(
        f"{league.get('name', '')} "
        f"• {fixture.get('date', '')[:16]} "
        f"• {fixture.get('status', {}).get('long', '')}"
    )


    # =====================================================
    # 12. ODDS DISPLAY
    # =====================================================

    st.divider()
    st.header("4. Cotes 1X2 automatiques")

    odds = st.session_state.selected_odds

    if odds:

        st.success(
            f"Cotes récupérées automatiquement "
            f"• {odds.get('bookmaker', 'Bookmaker')} "
            f"• {odds.get('source', 'API-Football')}"
        )

        a, b, c = st.columns(3)

        a.metric("Cote domicile", odds["home"])
        b.metric("Cote nul", odds["draw"])
        c.metric("Cote extérieur", odds["away"])

        display_probabilities(
            odds["home"],
            odds["draw"],
            odds["away"]
        )

    else:

        st.warning(
            "Aucune cote 1X2 n'a été renvoyée pour ce match par API-Football."
        )

        if st.session_state.odds_error:
            st.caption(st.session_state.odds_error)

        st.caption(
            "Les cotes ne sont pas garanties pour chaque ligue ou match. "
            "La disponibilité dépend de la couverture API."
        )

        if st.button(
            "Réessayer la récupération des cotes",
            key="retry_odds"
        ):

            with st.spinner("Nouvelle tentative..."):

                odds_result, odds_error, _ = automatic_odds(
                    fixture_id
                )

            st.session_state.selected_odds = odds_result
            st.session_state.odds_error = odds_error
            st.session_state.odds_checked_fixture = fixture_id

            st.rerun()


    # =====================================================
    # 13. ANALYSIS TABS
    # =====================================================

    tabs = st.tabs([
        "Forme récente",
        "H2H",
        "Classement",
        "Stats / Corners / Cartons",
        "Compositions & événements",
        "Score exact"
    ])


    # =====================================================
    # TAB 1 - RECENT FORM
    # =====================================================

    with tabs[0]:

        st.caption(
            "Les 5 derniers matchs terminés de chaque équipe. "
            "Archive locale prioritaire, API en secours."
        )

        col_home, col_away = st.columns(2)

        for col, team_id, team_name in [
            (col_home, home_id, home_name),
            (col_away, away_id, away_name)
        ]:

            with col:

                st.markdown(f"**{team_name}**")

                if st.button(
                    f"Charger : {team_name}",
                    key=f"form_{team_id}"
                ):

                    local_rows = get_local_form(
                        historical,
                        team_name,
                        selected_date
                    )

                    if not local_rows.empty:

                        st.info(
                            "Données issues de l'archive CSV locale."
                        )

                        show_form_rows(
                            local_rows,
                            team_name
                        )

                    else:

                        try:

                            start = selected_date - timedelta(days=180)

                            data = api_get(
                                "fixtures",
                                {
                                    "team": team_id,
                                    "from": start.isoformat(),
                                    "to": selected_date.isoformat(),
                                    "timezone": TIMEZONE
                                }
                            )

                            data = [
                                x for x in data
                                if x.get("fixture", {})
                                .get("status", {})
                                .get("short") in ["FT", "AET", "PEN"]
                            ]

                            data = sorted(
                                data,
                                key=lambda x: x.get("fixture", {}).get("date", ""),
                                reverse=True
                            )[:5]

                            rows = []

                            for x in data:

                                t = x.get("teams", {})
                                g = x.get("goals", {})
                                f = x.get("fixture", {})

                                rows.append({
                                    "Date": f.get("date", "")[:10],
                                    "Domicile": t.get("home", {}).get("name"),
                                    "Extérieur": t.get("away", {}).get("name"),
                                    "Score": f"{g.get('home')} - {g.get('away')}"
                                })

                            if rows:

                                st.dataframe(
                                    rows,
                                    use_container_width=True,
                                    hide_index=True
                                )

                            else:

                                st.info("Aucun match terminé trouvé.")

                        except Exception as exc:

                            show_api_error(exc)


    # =====================================================
    # TAB 2 - HEAD TO HEAD
    # =====================================================

    with tabs[1]:

        st.markdown(
            f"**Confrontations : {home_name} – {away_name}**"
        )

        if st.button(
            "Charger les 10 confrontations",
            key="load_h2h"
        ):

            try:

                start = selected_date - timedelta(days=3650)

                data = api_get(
                    "fixtures/headtohead",
                    {
                        "h2h": f"{home_id}-{away_id}",
                        "from": start.isoformat(),
                        "to": selected_date.isoformat()
                    }
                )

                data = sorted(
                    data,
                    key=lambda x: x.get("fixture", {}).get("date", ""),
                    reverse=True
                )[:10]

                rows = []

                for x in data:

                    t = x.get("teams", {})
                    g = x.get("goals", {})
                    f = x.get("fixture", {})

                    rows.append({
                        "Date": f.get("date", "")[:10],
                        "Domicile": t.get("home", {}).get("name"),
                        "Extérieur": t.get("away", {}).get("name"),
                        "Score": f"{g.get('home')} - {g.get('away')}"
                    })

                if rows:

                    st.dataframe(
                        rows,
                        use_container_width=True,
                        hide_index=True
                    )

                else:

                    st.info("Aucune confrontation disponible.")

            except Exception as exc:

                show_api_error(exc)


    # =====================================================
    # TAB 3 - STANDINGS
    # =====================================================

    with tabs[2]:

        st.markdown(
            f"**Classement : {league.get('name', '')}**"
        )

        st.caption(
            f"Saison demandée : {season}. "
            "Aucune ancienne saison ne sera affichée à sa place."
        )

        if st.button(
            "Charger le classement",
            key="load_standings"
        ):

            try:

                data = api_get(
                    "standings",
                    {
                        "league": league_id,
                        "season": season
                    }
                )

                rows = []

                for block in data:

                    for group in block.get(
                        "league", {}
                    ).get("standings", []):

                        for item in group:

                            team = item.get("team", {})
                            stats = item.get("all", {})

                            rows.append({
                                "Pos": item.get("rank"),
                                "Équipe": team.get("name"),
                                "Pts": item.get("points"),
                                "J": stats.get("played"),
                                "G": stats.get("win"),
                                "N": stats.get("draw"),
                                "P": stats.get("lose"),
                                "Diff": item.get("goalsDiff")
                            })

                if rows:

                    st.dataframe(
                        rows,
                        use_container_width=True,
                        hide_index=True
                    )

                else:

                    st.info("Classement indisponible.")

            except Exception as exc:

                show_api_error(exc)


    # =====================================================
    # TAB 4 - STATS / CORNERS / CARDS
    # =====================================================

    with tabs[3]:

        st.caption(
            "Corners et cartons jaunes viennent des statistiques "
            "officielles du match. Avant le coup d'envoi, ils ne "
            "sont généralement pas encore disponibles."
        )

        if st.button(
            "Charger les statistiques du match",
            key="load_stats"
        ):

            try:

                data = api_get(
                    "fixtures/statistics",
                    {"fixture": fixture_id}
                )

                st.session_state.last_stats = data

                if not data:
                    st.info("Statistiques indisponibles pour le moment.")

            except Exception as exc:

                st.session_state.last_stats = None

                show_api_error(exc)


        stats_data = st.session_state.last_stats

        if stats_data:

            summary = []

            for team_data in stats_data:

                team_name = team_data.get(
                    "team", {}
                ).get("name", "Équipe")

                values = {
                    normalize_name(x.get("type")): x.get("value")
                    for x in team_data.get("statistics", [])
                }

                summary.append({
                    "Équipe": team_name,
                    "Corners": values.get("corner kicks"),
                    "Cartons jaunes": values.get("yellow cards"),
                    "Cartons rouges": values.get("red cards")
                })

            st.subheader("Corners et cartons")

            st.dataframe(
                summary,
                use_container_width=True,
                hide_index=True
            )

            for team_data in stats_data:

                st.markdown(
                    f"**{team_data.get('team', {}).get('name', '')} — statistiques complètes**"
                )

                rows = [
                    {
                        "Statistique": x.get("type"),
                        "Valeur": x.get("value")
                    }
                    for x in team_data.get("statistics", [])
                ]

                st.dataframe(
                    rows,
                    use_container_width=True,
                    hide_index=True
                )

        else:

            st.info(
                "Pour un match à venir, les corners et cartons du match "
                "n'existent pas encore. Consulte les moyennes historiques "
                "ci-dessous si ton CSV contient HC/AC ou HY/AY."
            )


        # Historical averages

        if not historical.empty:

            st.subheader(
                "Moyennes historiques avant le match (archive CSV)"
            )

            def team_event_averages(team):

                n = normalize_name(team)

                hm = historical["HomeTeam"].map(normalize_name) == n
                am = historical["AwayTeam"].map(normalize_name) == n

                games = historical[
                    (hm | am)
                    & (historical["Date"] < pd.Timestamp(selected_date))
                ].sort_values(
                    "Date",
                    ascending=False
                ).head(10)

                if games.empty:
                    return None

                vals = {
                    "matchs": len(games)
                }

                for label, home_col, away_col in [
                    ("Corners", "HC", "AC"),
                    ("Jaunes", "HY", "AY"),
                    ("Rouges", "HR", "AR")
                ]:

                    if (
                        home_col in games.columns
                        and away_col in games.columns
                    ):

                        collected = []

                        for _, r in games.iterrows():

                            if normalize_name(r["HomeTeam"]) == n:
                                v = r[home_col]
                            else:
                                v = r[away_col]

                            if pd.notna(v):
                                collected.append(float(v))

                        vals[label] = (
                            round(sum(collected) / len(collected), 2)
                            if collected else None
                        )

                return vals


            avgs = []

            for team in (home_name, away_name):

                v = team_event_averages(team)

                if v:

                    avgs.append({
                        "Équipe": team,
                        "Matchs analysés": v["matchs"],
                        "Corners moyens": v.get("Corners"),
                        "Jaunes moyens": v.get("Jaunes"),
                        "Rouges moyens": v.get("Rouges")
                    })

            if avgs:

                st.dataframe(
                    avgs,
                    use_container_width=True,
                    hide_index=True
                )

            else:

                st.caption(
                    "Les colonnes HC/AC et HY/AY ne sont pas présentes "
                    "ou pas remplies dans les CSV chargés."
                )


    # =====================================================
    # TAB 5 - LINEUPS / EVENTS
    # =====================================================

    with tabs[4]:

        st.subheader("Compositions")

        if st.button(
            "Charger les compositions",
            key="load_lineups"
        ):

            try:

                data = api_get(
                    "fixtures/lineups",
                    {"fixture": fixture_id}
                )

                if not data:
                    st.info("Compositions non disponibles.")

                for td in data:

                    st.markdown(
                        f"**{td.get('team', {}).get('name', '')}**"
                    )

                    st.write(
                        "Formation :",
                        td.get("formation", "Non disponible")
                    )

                    players = []

                    for p in td.get("startXI", []):

                        player = p.get("player", {})

                        players.append({
                            "Joueur": player.get("name"),
                            "Numéro": player.get("number"),
                            "Position": player.get("pos")
                        })

                    if players:

                        st.dataframe(
                            players,
                            use_container_width=True,
                            hide_index=True
                        )

            except Exception as exc:

                show_api_error(exc)


        st.divider()
        st.subheader("Événements")

        if st.button(
            "Charger les événements",
            key="load_events"
        ):

            try:

                data = api_get(
                    "fixtures/events",
                    {"fixture": fixture_id}
                )

                rows = []

                for x in data:

                    rows.append({
                        "Minute": x.get("time", {}).get("elapsed"),
                        "Équipe": x.get("team", {}).get("name"),
                        "Joueur": x.get("player", {}).get("name"),
                        "Type": x.get("type"),
                        "Détail": x.get("detail")
                    })

                if rows:

                    st.dataframe(
                        rows,
                        use_container_width=True,
                        hide_index=True
                    )

                else:

                    st.info("Aucun événement disponible.")

            except Exception as exc:

                show_api_error(exc)


    # =====================================================
    # TAB 6 - EXACT SCORE
    # =====================================================

    with tabs[5]:

        st.subheader(
            "Score exact estimé par l'historique"
        )

        if historical.empty:

            st.info(
                "Charge d'abord l'archive CSV dans la section 1."
            )

        else:

            model = exact_score_model(
                historical,
                home_name,
                away_name,
                selected_date
            )

            if not model:

                st.info(
                    "Pas assez de matchs historiques pour calculer un score estimé."
                )

            else:

                hp, ap, lh, la, scores = model

                x, y = st.columns(2)

                x.metric(
                    f"Buts marqués moyens — {home_name}",
                    f"{hp['scored']:.2f}"
                )

                y.metric(
                    f"Buts marqués moyens — {away_name}",
                    f"{ap['scored']:.2f}"
                )

                st.caption(
                    f"Buts attendus estimés : "
                    f"{home_name} {lh:.2f} "
                    f"• {away_name} {la:.2f}. "
                    "Modèle Poisson simple basé sur les 10 derniers matchs."
                )

                score_df = pd.DataFrame(scores)[
                    ["Score exact", "Estimation modèle"]
                ]

                score_df["Estimation modèle"] = (
                    score_df["Estimation modèle"]
                    .round(2)
                    .astype(str) + "%"
                )

                st.dataframe(
                    score_df,
                    use_container_width=True,
                    hide_index=True
                )

                st.warning(
                    "Ce score est une estimation statistique indépendante "
                    "des cotes. Il ne garantit pas le résultat réel."
                )


    # =====================================================
    # 14. HISTORICAL ODDS COMPARISON
    # =====================================================

    st.divider()
    st.header("📊 5. Comparaison historique des cotes")

    if historical.empty:

        st.info(
            "Charge d'abord ton archive historique dans la section 1."
        )

    elif st.session_state.selected_odds:

        current = st.session_state.selected_odds

        st.success(
            f"Comparaison basée sur les cotes de "
            f"{current.get('bookmaker', 'Bookmaker')} "
            f"— {current.get('source', 'API-Football')}."
        )

        if st.button(
            "Afficher les 5 matchs historiques similaires",
            key="automatic_similar"
        ):

            show_similar_matches(
                historical,
                current["home"],
                current["draw"],
                current["away"],
                selected_date
            )

    else:

        st.info(
            "Les cotes de ce match ne sont pas disponibles dans le flux API. "
            "La comparaison par cotes sera proposée dès qu'elles seront "
            "disponibles ; aucune cote fictive n'est créée."
        )


else:

    st.info(
        "Choisis une date puis clique sur « Charger les matchs »."
    )


# =========================================================
# FOOTER
# =========================================================

st.divider()

st.caption(
    "ODDS INTELLIGENCE V7 • Local private version • "
    "Les données indisponibles ne sont jamais remplacées par des chiffres inventés."
)

