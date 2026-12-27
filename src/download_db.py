import os
import zipfile
import io
import urllib.parse
import logging
from pathlib import Path
from dotenv import load_dotenv
import requests

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Load env from .env in repo root directory
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()

def download_github_databases():
    # Check if download is enabled
    download_enabled = os.environ.get("DOWNLOAD_DB_FROM_GITHUB", "false").lower() == "true"
    if not download_enabled:
        logger.info("GitHub database download is disabled (DOWNLOAD_DB_FROM_GITHUB is not true).")
        return

    repo = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GITHUB_TOKEN")

    if not repo or not token:
        logger.warning("DOWNLOAD_DB_FROM_GITHUB is True, but GITHUB_REPOSITORY or GITHUB_TOKEN is not set in .env")
        return

    logger.info(f"Checking for latest database artifact in repository '{repo}'...")

    # Resolve local database paths
    base_dir = Path(__file__).resolve().parent.parent
    db_path = os.environ.get("DB_PATH", "market_indicators.db")
    stock_price_db_path = os.environ.get("STOCK_PRICE_DB_PATH", "stock_prices.db")

    if not os.path.isabs(db_path):
        db_path = str(base_dir / db_path)
    if not os.path.isabs(stock_price_db_path):
        stock_price_db_path = str(base_dir / stock_price_db_path)

    # 1. Fetch artifacts from GitHub (filtered by exact name + paginated, no cross-market fallback)
    target_market = os.environ.get("INFERENCE_TARGET", os.environ.get("TARGET_MARKET", "")).strip().split(",")[0].strip()
    target_name = f"stock-databases-{target_market}" if target_market else "stock-databases"

    base_url = f"https://api.github.com/repos/{repo}/actions/artifacts"
    api_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Python-requests",
    }

    try:
        matched_artifact = None
        max_pages = 5
        for page in range(1, max_pages + 1):
            params = {"per_page": 100, "page": page, "name": target_name}
            api_resp = requests.get(base_url, headers=api_headers, params=params, timeout=30)
            api_resp.raise_for_status()
            data = api_resp.json()

            artifacts = data.get("artifacts", [])
            if not artifacts:
                break
            for art in artifacts:
                if art.get("expired"):
                    continue
                if art.get("name") == target_name:
                    matched_artifact = art
                    break
            if matched_artifact or len(artifacts) < 100:
                break

        if not matched_artifact:
            logger.warning(
                f"No non-expired artifact matching exact name '{target_name}' found in GitHub "
                "(refusing cross-market fallback to prevent DB contamination)."
            )
            return

        latest_artifact = matched_artifact
        artifact_id = latest_artifact["id"]
        logger.info(f"Found artifact '{latest_artifact.get('name')}' (ID: {artifact_id}) created at {latest_artifact['created_at']}.")

        # 2. Get the redirect URL first.
        #    GitHub API redirects to Azure Blob Storage for the actual ZIP.
        #    urllib's default handler forwards the Authorization header on redirect,
        #    which Azure rejects with 401. Fix: intercept the redirect, extract the
        #    Location URL, then download from the blob URL *without* Authorization.
        download_url = f"https://api.github.com/repos/{repo}/actions/artifacts/{artifact_id}/zip"
        logger.info("Resolving artifact download URL...")
        redir_resp = requests.get(download_url, headers=api_headers, timeout=30, allow_redirects=False)
        blob_url = None
        if redir_resp.status_code in (301, 302, 303, 307, 308) and "Location" in redir_resp.headers:
            blob_url = redir_resp.headers["Location"]
            parsed = urllib.parse.urlparse(blob_url)
            if parsed.scheme != "https":
                raise RuntimeError(f"Refusing non-HTTPS artifact redirect URL scheme: {parsed.scheme}")
            logger.info(f"Redirect captured → blob host: {parsed.netloc}")
        elif redir_resp.ok:
            blob_url = redir_resp.url
        else:
            redir_resp.raise_for_status()

        if not blob_url:
            raise RuntimeError("Could not resolve artifact blob URL.")

        # 3. Download the actual ZIP from the blob URL.
        #    No Authorization header — Azure Blob Storage rejects it with 401.
        logger.info("Downloading database artifact ZIP (this might take a few moments)...")
        blob_resp = requests.get(blob_url, headers={"User-Agent": "Python-requests"}, timeout=60)
        blob_resp.raise_for_status()
        zip_data = blob_resp.content

        # 4. Unzip the databases
        logger.info("Extracting database files...")
        with zipfile.ZipFile(io.BytesIO(zip_data)) as z:
            namelist = z.namelist()
            for name in namelist:
                basename = os.path.basename(name)
                if basename == "stock_prices.db":
                    logger.info(f"Extracting {name} -> {stock_price_db_path}")
                    os.makedirs(os.path.dirname(stock_price_db_path), exist_ok=True)
                    with open(stock_price_db_path, "wb") as f:
                        f.write(z.read(name))
                elif basename == "market_indicators.db":
                    logger.info(f"Extracting {name} -> {db_path}")
                    os.makedirs(os.path.dirname(db_path), exist_ok=True)
                    with open(db_path, "wb") as f:
                        f.write(z.read(name))

        logger.info("Database sync from GitHub completed successfully.")

    except Exception as e:
        logger.error(f"Failed to download/extract database cache from GitHub: {e}", exc_info=True)

if __name__ == "__main__":
    download_github_databases()
