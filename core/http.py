"""HTTP-session med automatiska omförsök (429/5xx) för alla datakällor."""
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def make_session(user_agent: str, retries: int = 3, retry_429: bool = True) -> requests.Session:
    """retry_429=False: 429 görs inte om utan syns direkt (Yahoo – varje nytt försök förlänger spärren)."""
    s = requests.Session()
    statuses = (429, 500, 502, 503, 504) if retry_429 else (500, 502, 503, 504)
    retry = Retry(total=retries, backoff_factor=2, status_forcelist=statuses,
                  allowed_methods=frozenset(["GET", "POST"]), respect_retry_after_header=True)
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers["User-Agent"] = user_agent
    return s
