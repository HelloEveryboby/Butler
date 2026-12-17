import urllib.request

from butler.core.constants import DATA_DIR
from package.core_utils.config_loader import config_loader
from package.core_utils.log_manager import LogManager

logger = LogManager.get_logger(__name__)

# Essential assets mapping
ESSENTIAL_ASSETS = ["assets/settings_icon.png", "audio/activate.wav", "audio/butler.wav"]


def download_essential_assets():
    """Checks for missing essential assets and downloads them."""
    base_dir = DATA_DIR / "external_flash"

    logger.info("Checking for essential assets...")

    base_url = config_loader.get(
        "update_source.assets_base_url",
        "https://raw.githubusercontent.com/HelloEveryboby/Butler/main/data/external_flash/",
    )

    for rel_path in ESSENTIAL_ASSETS:
        url = base_url + rel_path
        target_path = base_dir / rel_path
        if not target_path.exists():
            try:
                logger.info(f"Downloading missing asset from {url}...")
                target_path.parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(url, target_path)
                logger.info(f"Successfully downloaded {rel_path}.")
            except Exception as e:
                # 缺素材不影响主流程（图标/提示音可选），一条提示即可
                logger.warning("素材 %s 未能获取（可选文件，不影响启动）：%s", rel_path, e)


if __name__ == "__main__":
    download_essential_assets()
