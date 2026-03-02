# pip install tabula-py[jpype]

from datetime import datetime
from dateutil.relativedelta import relativedelta
from pathlib import Path

import pandas as pd
import tabula  # jpype1==1.5.0 - important


# --- Configuration ---
# Update these values before each revision (see howto_indices.txt for details).

THRESHOLDS = {
    "2024-12": {
        "WIG20": 0.1147,
        "mWIG40": 0.0122,
        "sWIG80": 0.0046,
    },
    "2025-03": {
        "WIG20": 0.1144,
        "mWIG40": 0.0100,
        "sWIG80": 0.0039,
    },
    "2025-06": {
        "WIG20": 0.1010,
        "mWIG40": 0.0103,
        "sWIG80": 0.0044,
    },
    "2025-12": {
        "WIG20": 0.0420,
        "mWIG40": 0.0104,
        "sWIG80": 0.0038,
    },
    "2026-03": {
        "WIG20": 0.0911,
        "mWIG40": 0.0114,
        "sWIG80": 0.0040,
    },
}

THRESHOLD = THRESHOLDS["2026-03"]
GPW_FULL_TABLE_DATE = "2026-02-23"
INDICES_DATE = "2026-02-13"
RANKING_DATE = "2026-02-18"

DATE_RANGE_START = "2025-02"  # first month of the 12-month window
DATE_RANGE_END = "2026-01"  # last month of the 12-month window

WIG_REVISION_PDF = "data/input/gpw/2025_12_12_3_Portfele_rewizja_indeksow_GR.pdf"
WIG_REVISION_PAGES = "1-9"
WIGDIVPLUS_PAGES = "16-17"
REVISION_SUFFIX = "202512"


# --- Helpers ---


def get_dates_of_interest() -> list[str]:
    """Return sorted list of YYYY-MM strings from DATE_RANGE_START to DATE_RANGE_END."""
    start = datetime.strptime(DATE_RANGE_START, "%Y-%m")
    end = datetime.strptime(DATE_RANGE_END, "%Y-%m")

    dates = []
    current = start
    while current <= end:
        dates.append(current.strftime("%Y-%m"))
        current += relativedelta(months=1)

    return dates


def parse_share_count(value) -> int | float:
    """Parse a share count string like '882 081 020' into an int. Returns NaN as-is."""
    if pd.isna(value):
        return value
    return int(value.replace(" ", ""))


# --- Step 1: Shares dictionary ---


def create_shares_dict(date: str) -> None:
    """
    Creates a CSV file with the name, ISIN and abbreviation of the shares listed on GPW [main market, no flags].
    Source: https://www.gpw.pl/akcje [wszystkie kolumny]
    """

    file_path = f"data/input/gpw/akcje_{date}.xls"
    dfs = pd.read_html(file_path)
    df = dfs[0]

    # select the columns with the name, ISIN and abbreviation
    df = df.iloc[:, 2:5]
    df.columns = ["name", "ISIN", "abbv"]

    # drop NAs and columns with flags
    df.dropna(inplace=True)
    df = df[~df["name"].str.contains("/")]

    # save the file
    print("Saving the shares dictionary... gpw_shares_dict.csv")
    df.to_csv("data/results/gpw_shares_dict.csv", index=False)


# --- Step 2: WIG components from revision PDF ---


def create_wig_data() -> None:
    """
    Creates a CSV file with the components of the WIG index.
    Source: https://gpwbenchmark.pl
    """

    dfs = tabula.read_pdf(
        WIG_REVISION_PDF, pages=WIG_REVISION_PAGES, force_subprocess=True
    )

    # get rid of extraneous rows and columns
    dfs = [df.iloc[2:] for df in dfs]
    df = pd.concat(dfs)
    df.drop(columns=["Unnamed: 0"], inplace=True)

    # save the file
    print("Saving the WIG data... wig.csv")
    df.to_csv("data/results/wig.csv", index=False)


# --- Step 3: Aggregate Stooq daily data per month ---


def aggregate_stooq_data_to_month(year_month: str) -> None:
    """
    Creates a CSV file with the daily data on stocks for a given month.
    Source: https://stooq.pl/ Polska / dzienne / ASCII
    """

    files = Path("data/input/stooq/d_pl_txt/data/daily/pl/wse stocks").glob("*.txt")
    dfs = []

    for file in files:
        try:
            df = pd.read_csv(file)
            df["<DATE>"] = df["<DATE>"].astype(str)
            df = df[df["<DATE>"].str.startswith(year_month.replace("-", ""))]
            dfs.append(df)
        except pd.errors.EmptyDataError:
            pass

    df = pd.concat(dfs)
    Path("data/results/stooq").mkdir(parents=True, exist_ok=True)
    print(f"Saving the stooq data... stooq/{year_month}.csv")
    df.to_csv(f"data/results/stooq/{year_month}.csv", index=False)


# --- Step 4: Calculate MWO (median daily volume / share count) ---


def calculate_mwo(year_month: str) -> None:
    """Calculates the MWO for each of the stocks in a given month and saves it to a CSV file."""

    df = pd.read_csv(f"data/results/stooq/{year_month}.csv")

    dates = df["<DATE>"].unique()
    tickers = df["<TICKER>"].unique()

    # create all combinations of tickers and dates
    all_combs = pd.merge(
        pd.DataFrame(tickers, columns=["<TICKER>"]),
        pd.DataFrame(dates, columns=["<DATE>"]),
        how="cross",
    )

    df.drop(
        columns=[
            "<PER>",
            "<TIME>",
            "<OPEN>",
            "<HIGH>",
            "<LOW>",
            "<CLOSE>",
            "<OPENINT>",
        ],
        inplace=True,
    )

    # combine combs with actual data
    df = pd.merge(all_combs, df, how="outer", on=["<TICKER>", "<DATE>"])

    df.fillna({"<VOL>": 0}, inplace=True)

    # group by ticker, get the median volume for each stock, round and rename
    df = df.groupby(["<TICKER>"]).agg({"<VOL>": "median"}).reset_index()
    df["<VOL>"] = df["<VOL>"].round(0)
    df.rename(columns={"<VOL>": "Median daily volume"}, inplace=True)

    # get the data on free float of each of the stocks
    ff_vol_df = pd.read_csv("data/results/wig.csv")
    ff_vol_df = ff_vol_df[["Kod ISIN", "Kurs", "Liczba akcji"]]

    # get the data on the names/isins/abbvs
    names_dict_df = pd.read_csv("data/results/gpw_shares_dict.csv")

    # run the merges to align data
    ff_vol_df = pd.merge(
        ff_vol_df, names_dict_df, left_on="Kod ISIN", right_on="ISIN", how="left"
    )

    df = pd.merge(df, ff_vol_df, left_on="<TICKER>", right_on="abbv", how="left")

    df["Liczba akcji"] = df["Liczba akcji"].apply(parse_share_count)

    # calculate the MWO
    df["MWO (%)"] = df.apply(
        lambda x: (
            round((x["Median daily volume"] / x["Liczba akcji"]) * 100, 4)
            if not pd.isna(x["Liczba akcji"])
            else None
        ),
        axis=1,
    )

    # calculate the FF market cap
    # df["FF MCap [kk]"] = df.apply(
    #     lambda x: (
    #         round(
    #             float(x["Kurs"].replace(" ", "").replace(",", "."))
    #             * x["Liczba akcji"]
    #             / 10**6,
    #             3,
    #         )
    #         if not pd.isna(x["Kurs"])
    #         else None
    #     ),
    #     axis=1,
    # )

    print(f"Saving the MWO data... mwo_{year_month}.csv")
    df.to_csv(f"data/results/stooq/mwo_{year_month}.csv", index=False)


# --- Step 5: Apply MWO thresholds ---


def apply_mwo_thresholds(thresholds: dict) -> None:
    """
    Source: https://www.gpwbenchmark.pl/komunikaty-i-uchwaly-gpw_czytaj?cmn_id=2449&title=WIG20,+mWIG40,+sWIG80+i+WIG30+(Komunikat)
    """

    for date in get_dates_of_interest():
        file_name = f"data/results/stooq/mwo_{date}.csv"
        df = pd.read_csv(file_name)

        df["MWO (%)"] = df["MWO (%)"].astype(float)
        df["MWO (%)"] = df["MWO (%)"].fillna(0)

        for index, threshold in thresholds.items():
            df[f"MWO met for {index}"] = df["MWO (%)"].apply(
                lambda x: 1 if x > threshold else 0
            )

        df.to_csv(file_name, index=False)

    dfs = [
        pd.read_csv(f"data/results/stooq/mwo_{d}.csv") for d in get_dates_of_interest()
    ]

    df = pd.concat(dfs, ignore_index=True)

    df = (
        df.groupby("<TICKER>")
        .agg(
            {
                "MWO met for WIG20": "sum",
                "MWO met for mWIG40": "sum",
                "MWO met for sWIG80": "sum",
            }
        )
        .reset_index()
    )
    df.rename(columns={x: f"{x}_12" for x in df.columns[1:]}, inplace=True)

    df.to_csv("data/results/stooq/mwo_summarized_12.csv", index=False)

    # since the dates are in ascending order, we need the last 6 dates
    df = pd.concat(dfs[-6:], ignore_index=True)

    df = (
        df.groupby("<TICKER>")
        .agg(
            {
                "MWO met for WIG20": "sum",
                "MWO met for mWIG40": "sum",
                "MWO met for sWIG80": "sum",
            }
        )
        .reset_index()
    )

    df.rename(columns={x: f"{x}_6" for x in df.columns[1:]}, inplace=True)

    df.to_csv("data/results/stooq/mwo_summarized_6.csv", index=False)


# --- Step 6: Ranking candidates (top 75% by market cap) ---


def get_ranking_candidates(date: str) -> None:
    """
    Creates a CSV file with candidates for the ranking.
    Requires two sources:
        - list of WIG components [get it from create_wig_data()]
        - values of the shares on the given date
        [e.g. https://www.gpw.pl/archiwum-notowan?fetch=0&type=10&instrument=&date=22-11-2024&show_x=Poka%C5%BC+wyniki]
    """

    wig_df = pd.read_csv("data/results/wig.csv")
    wig_df = wig_df[["Kod ISIN", "Nazwa", "Liczba akcji"]]

    # wig_df['Liczba akcji'] = wig_df.apply(
    #     lambda x: '882 081 020' if x['Nazwa'] == 'PKOBP' else x['Liczba akcji'], axis=1
    # )  # HC

    # load the data from the XLS file from gpw.pl
    values_df = pd.read_excel(f"data/input/gpw/_{date}_akcje.xls")

    values_df = values_df[["ISIN", "Kurs zamknięcia"]]

    df = pd.merge(values_df, wig_df, left_on="ISIN", right_on="Kod ISIN", how="inner")

    df.drop(columns=["Kod ISIN"], inplace=True)

    df["Liczba akcji"] = df["Liczba akcji"].apply(parse_share_count)

    df['cap'] = df['Kurs zamknięcia'] * df['Liczba akcji']
    df.sort_values(by='cap', ascending=False, inplace=True)
    df.reset_index(drop=True, inplace=True)
    df.index += 1

    # drop the last quartile
    df = df[df.index <= (df.shape[0] * 0.75)]

    print(f"Saving the ranking candidates for {date}... ranking_candidates_{date}.csv")
    df.to_csv(f"data/results/ranking_candidates_{date}.csv", index=False)


# --- Step 7: Calculate sT (turnover share over 12 months) ---


def calculate_st(date: str) -> None:
    """Calculate % of the total volume (price volume) for each stock [in the ranking] in the last 12 months."""

    dates = get_dates_of_interest()

    dfs = [pd.read_csv(f"data/results/stooq/{d}.csv") for d in dates]

    df = pd.concat(dfs, ignore_index=True)

    df['price_volume'] = (df['<CLOSE>'] + df['<OPEN>']) / 2 * df['<VOL>']

    df = df.groupby('<TICKER>').agg({'price_volume': 'sum'}).reset_index()

    names_dict_df = pd.read_csv("data/results/gpw_shares_dict.csv")[["abbv", "ISIN"]]

    df = pd.merge(df, names_dict_df, left_on="<TICKER>", right_on="abbv", how="inner")

    candidates_df = pd.read_csv(f"data/results/ranking_candidates_{date}.csv")[
        ["ISIN", "Nazwa"]
    ]

    df = pd.merge(df, candidates_df, on="ISIN", how="inner")

    total_price_volume = df['price_volume'].sum()

    df['sT'] = ((df['price_volume'] / total_price_volume) * 100).round(4)

    print("Saving the sT data...")
    df.to_csv(f"data/results/sT_{date}.csv", index=False)


# --- Step 8: Calculate sC (capitalization share on a single day) ---


def calculate_sc(date: str) -> None:
    """Calculate % of the value in free float across all companies for each stock on a single day."""

    df = pd.read_csv(f"data/results/ranking_candidates_{date}.csv")

    total_ff_price_volume = df['cap'].sum()

    df['sC'] = ((df['cap'] / total_ff_price_volume) * 100).round(4)

    print("Saving the sC data...sC.csv")
    df.to_csv(f"data/results/sC_{date}.csv", index=False)


# --- Step 9: Clean & transform current WIG index components ---


def clean_transform_wig_components(date: str) -> None:
    """
    Creates a CSV file with the components of the WIG index.
    Sources:
    https://gpwbenchmark.pl/komunikaty-i-uchwaly-gpw_czytaj?cmn_id=2583  # 2025-06-13
    https://gpwbenchmark.pl/komunikaty-i-uchwaly-gpw_czytaj?cmn_id=2647  # 2025-09-12
    """

    ticker_df = pd.read_csv("data/results/gpw_shares_dict.csv")
    ticker_df = ticker_df[["ISIN", "abbv"]]
    ticker_df.rename(columns={"abbv": "_ticker"}, inplace=True)

    def transform_auto_df(df: pd.DataFrame) -> pd.DataFrame:
        df = df.merge(ticker_df, left_on="Kod ISIN", right_on="ISIN", how="left")

        for col in df.columns:
            if 'Unnamed' in col:
                df.drop(columns=[col], inplace=True)

        df['Lp.'] = df['Lp.'].astype(int)
        df['Kurs'] = df['Kurs'].str.replace(' ', '').str.replace(',', '.').astype(float)
        df['Liczba akcji'] = df['Liczba akcji'].str.replace(' ', '').astype(int)
        df['Udział (%)'] = df['Udział (%)'].str.replace(',', '.').astype(float)
        df['_pakiet_PLN'] = df.apply(
            lambda x: round(x['Kurs'] * x['Liczba akcji']), axis=1
        )

        return df

    # WIG

    dfs = tabula.read_pdf(
        WIG_REVISION_PDF, pages=WIG_REVISION_PAGES, force_subprocess=True
    )

    # get rid of extraneous rows and columns
    dfs = [df.iloc[2:] for df in dfs]
    df = pd.concat(dfs)

    df = transform_auto_df(df)
    df.to_csv(f"data/results/wig{REVISION_SUFFIX}.csv", index=False)

    # WIGdivplus

    dfs = tabula.read_pdf(
        WIG_REVISION_PDF,
        pages=WIGDIVPLUS_PAGES,
        stream=True,
        force_subprocess=True,
    )
    dfs = [df.iloc[2:] for df in dfs]
    df = pd.concat(dfs)

    df = transform_auto_df(df)

    df.to_csv(f"data/results/wigdivplus{REVISION_SUFFIX}.csv", index=False)

    """WIG20, mWIG40, sWIG80 (and other potentially necessary WIG-related files) - it can be created either:
    - or automatically from another PDF file with revision data and some cleaning
    - manually from https://gpwbenchmark.pl/notowania with extra info
    """

    # auto version

    # file_path2 = f"data/input/gpw/Portfele_WIG20_mWIG40_sWIG80_WIG30_2025_09_04.pdf"

    # dfs = tabula.read_pdf(
    #     file_path2,
    #     pages="1",
    #     stream=True,
    #     force_subprocess=True,
    # )  # HC pages
    # dfs = [df.iloc[2:] for df in dfs]
    # df = pd.concat(dfs)

    # # WIG20 file fix
    # df = df.iloc[:-2, :]  # drop last two rows [reserve list]
    # df.rename(columns={'Lp. Kod': 'Kod ISIN', 'Kurs (zł)': 'Kurs'}, inplace=True)
    # df['Kod ISIN'] = df['Kod ISIN'].str.split(' ').str[-1]
    # df['Lp.'] = [i for i in range(1, len(df) + 1)]

    # df = transform_auto_df(df)

    # df.to_csv("data/input/wig20_auto.csv", index=False)

    # "manual" version

    def transform_manual_df(df: pd.DataFrame) -> pd.DataFrame:
        df = df.merge(ticker_df, left_on="Kod ISIN", right_on="ISIN", how="left")

        for col in ['Pakiet', 'Pakiet (PLN)']:
            df[col] = df[col].str.replace('\xa0', '').str.replace(' ', '').astype(int)

        df['Udział w portfelu (%)'] = df['Udział w portfelu (%)'] / 1000

        df['Udział w obrotach akcjami i PDA na sesji (%)'] = (
            df['Udział w obrotach akcjami i PDA na sesji (%)']
            .str.replace(',', '.')
            .astype(float)
        )

        return df

    indices_date_str = datetime.strptime(date, "%Y-%m-%d").strftime("%Y%m%d")

    main_df = pd.DataFrame()

    df = pd.read_csv(f"data/input/gpw/wig20_{indices_date_str}.csv")
    df = transform_manual_df(df)
    df.to_csv("data/results/wig20.csv", index=False)

    main_df = df[['Kod ISIN']].copy()
    main_df['index'] = 'WIG20'

    df = pd.read_csv(f"data/input/gpw/mwig40_{indices_date_str}.csv")
    df = transform_manual_df(df)
    df.to_csv("data/results/mwig40.csv", index=False)

    df = df[['Kod ISIN']].copy()
    df['index'] = 'mWIG40'
    main_df = pd.concat([main_df, df], ignore_index=True)

    df = pd.read_csv(f"data/input/gpw/swig80_{indices_date_str}.csv")
    df = transform_manual_df(df)
    df.to_csv("data/results/swig80.csv", index=False)
    df = df[['Kod ISIN']].copy()
    df['index'] = 'sWIG80'
    main_df = pd.concat([main_df, df], ignore_index=True)

    main_df.rename(columns={'Kod ISIN': 'ISIN'}, inplace=True)
    main_df.to_csv("data/results/all_wig_indices.csv", index=False)


# --- Step 10: Final ranking ---


def create_ranking(date: str) -> None:
    """
    Create the ranking of stocks based on the date.
    The ranking is based on the sT and sC values calculated previously.
    """

    st_df = pd.read_csv(f"data/results/sT_{date}.csv")[
        ["<TICKER>", "ISIN", "Nazwa", "sT"]
    ]
    sc_df = pd.read_csv(f"data/results/sC_{date}.csv")[
        ["ISIN", "Kurs zamknięcia", "Liczba akcji", "cap", "sC"]
    ]
    sc_df.rename(columns={"cap": "ff_cap"}, inplace=True)
    sc_df['ff_cap'] = sc_df['ff_cap'].apply(lambda x: round(x / 10**6))
    mwo_12 = pd.read_csv("data/results/stooq/mwo_summarized_12.csv")
    mwo_6 = pd.read_csv("data/results/stooq/mwo_summarized_6.csv")

    # merge the dataframes on ticker
    df = pd.merge(st_df, sc_df, on="ISIN", how="inner")
    df = pd.merge(df, mwo_12, on="<TICKER>", how="inner")
    df = pd.merge(df, mwo_6, on="<TICKER>", how="inner")

    # calculate the ranking points
    df["points"] = (0.4 * df["sT"]) + (0.6 * df["sC"])
    df["points"] = df["points"].round(4)

    # sort by ranking points
    df.sort_values(by="points", ascending=False, inplace=True)

    # run the merges to align data - redundant?
    # names_dict_df = pd.read_csv("data/results/gpw_shares_dict.csv")
    # df = pd.merge(df, names_dict_df, left_on="<TICKER>", right_on="abbv", how="inner")

    df['ranking place'] = range(1, len(df) + 1)

    for col in df.columns:
        if col.endswith("_12"):
            df[f"{col} qualified"] = df[col].apply(lambda x: 1 if x >= 8 else 0)
        elif col.endswith("_6"):
            df[f"{col} qualified"] = df[col].apply(lambda x: 1 if x >= 4 else 0)

    for ind in ["WIG20", "mWIG40", "sWIG80"]:
        df[f"qualified for {ind}"] = df.apply(
            lambda x: (
                1
                if x[f"MWO met for {ind}_12 qualified"]
                or x[f"MWO met for {ind}_6 qualified"]
                else 0
            ),
            axis=1,
        )

    df = df[
        [
            "ranking place",
            "Nazwa",
            "<TICKER>",
            "ISIN",
            "points",
            "sT",
            "sC",
            "Kurs zamknięcia",
            "Liczba akcji",
            "ff_cap",
            "qualified for WIG20",
            "qualified for mWIG40",
            "qualified for sWIG80",
        ]
    ]

    indices_df = pd.read_csv("data/results/all_wig_indices.csv")
    df = pd.merge(df, indices_df, on="ISIN", how="left")

    print(f"Saving the ranking data for {date}... ranking_{date}.csv")
    df.to_csv(f"data/results/ranking_{date}.csv", index=False)

    df.sort_values(by="ff_cap", ascending=False, inplace=True)
    df['ranking place'] = range(1, len(df) + 1)
    df.to_csv(f"data/results/ranking_by_cap_{date}.csv", index=False)


# --- Orchestration ---


def prepare_input_files() -> None:
    """Run transformations on input files for further analysis."""

    create_shares_dict(GPW_FULL_TABLE_DATE)
    create_wig_data()

    for d in get_dates_of_interest():
        print(d)
        aggregate_stooq_data_to_month(d)
        calculate_mwo(d)

    apply_mwo_thresholds(THRESHOLD)

    get_ranking_candidates(RANKING_DATE)

    calculate_st(RANKING_DATE)

    calculate_sc(RANKING_DATE)

    clean_transform_wig_components(INDICES_DATE)

    create_ranking(RANKING_DATE)


def main() -> None:
    prepare_input_files()


if __name__ == "__main__":
    main()
