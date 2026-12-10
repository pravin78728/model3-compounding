import requests
import pandas as pd
from io import BytesIO
import zipfile
import psycopg2
from psycopg2.extras import execute_values
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta

load_dotenv()

headers = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Referer': 'https://www.nseindia.com'
}

def get_nifty500_symbols(conn):
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT symbol FROM index_membership
        WHERE index_name = 'Nifty 500'
        AND (valid_to IS NULL OR valid_to > CURRENT_DATE)
    """)
    symbols = {row[0] for row in cur.fetchall()}
    cur.close()
    return symbols

def fetch_bhavcopy(date):
    date_str = date.strftime('%Y%m%d')
    url = f'https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{date_str}_F_0000.csv.zip'
    r = requests.get(url, headers=headers)
    if r.status_code != 200:
        print(f"No data for {date.strftime('%Y-%m-%d')} (status {r.status_code})")
        return None
    z = zipfile.ZipFile(BytesIO(r.content))
    df = pd.read_csv(z.open(z.namelist()[0]))
    df = df[df['SctySrs'] == 'EQ'].copy()
    df = df[['TckrSymb', 'TradDt', 'OpnPric', 'HghPric', 'LwPric', 'ClsPric', 'TtlTradgVol']].copy()
    df.columns = ['symbol', 'date', 'open_price', 'high_price', 'low_price', 'close_price', 'volume']
    df['date'] = pd.to_datetime(df['date']).dt.date
    df = df.dropna()
    return df

today = datetime.today()
days_fetched = 0

conn = psycopg2.connect(os.getenv('DATABASE_URL'))

# Load Nifty 500 symbols once
nifty500 = get_nifty500_symbols(conn)
print(f"Nifty 500 symbols loaded: {len(nifty500)}")

cur = conn.cursor()

for i in range(10):
    date = today - timedelta(days=i)
    if date.weekday() >= 5:
        continue
    df = fetch_bhavcopy(date)
    if df is not None:
        # Filter to Nifty 500 only before inserting
        df = df[df['symbol'].isin(nifty500)]
        print(f"Fetched {len(df)} Nifty500 stocks for {date.strftime('%Y-%m-%d')}")
        rows = list(df.itertuples(index=False, name=None))
        execute_values(cur, """
            INSERT INTO prices (symbol, date, open_price, high_price, low_price, close_price, volume)
            VALUES %s
            ON CONFLICT (symbol, date) DO UPDATE SET
                open_price = EXCLUDED.open_price,
                high_price = EXCLUDED.high_price,
                low_price = EXCLUDED.low_price,
                close_price = EXCLUDED.close_price,
                volume = EXCLUDED.volume
        """, rows)
        conn.commit()
        print(f"Upserted {cur.rowcount} rows for {date.strftime('%Y-%m-%d')}")
        days_fetched += 1
    if days_fetched >= 3:
        break

cur.close()
conn.close()
print("Done.")
