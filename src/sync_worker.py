import os
import sys
import logging

# Add current workspace directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import coa_cache, tally_connector

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "db", "sync.log"))
    ]
)
logger = logging.getLogger(__name__)

def run_sync(port: int = 9000, company_name: str = "Default Company"):
    logger.info(f"Starting Delta Sync for '{company_name}' on port {port}...")
    
    # Initialize DB if missing
    coa_cache.init_db()
    
    # Get current sync status to find last_alter_id
    status = coa_cache.get_sync_status(company_name)
    last_alter_id = status.get("last_alter_id", 0)
    logger.info(f"Last Alter ID: {last_alter_id}")
    
    try:
        # Fetch data using SVFROMALTERID
        ledgers = tally_connector.fetch_ledgers_from_tally(port, last_alter_id)
        items = tally_connector.fetch_stock_items_from_tally(port, last_alter_id)
        groups = tally_connector.fetch_groups_from_tally(port, last_alter_id)
        
        # Calculate new Max Alter ID
        max_alter = last_alter_id
        for l in ledgers: max_alter = max(max_alter, l.get("alter_id", 0))
        for i in items: max_alter = max(max_alter, i.get("alter_id", 0))
        for g in groups: max_alter = max(max_alter, g.get("alter_id", 0))
        
        if ledgers or items or groups:
            coa_cache.update_ledgers(ledgers, clear_existing=(last_alter_id == 0))
            coa_cache.update_stock_items(items, clear_existing=(last_alter_id == 0))
            coa_cache.update_groups(groups, clear_existing=(last_alter_id == 0))
            
            # Count total (not just delta)
            total_ledgers = len(coa_cache.get_all_ledgers())
            total_items = len(coa_cache.get_all_stock_items())
            
            coa_cache.update_sync_metadata(company_name, total_ledgers, total_items, max_alter)
            
            logger.info(f"Sync Complete! Added/Updated {len(ledgers)} ledgers, {len(items)} items, {len(groups)} groups.")
            logger.info(f"New Master Alter ID: {max_alter}. Total Ledgers in Cache: {total_ledgers}")
        else:
            logger.info("No new changes detected in Tally (Delta Sync found 0 new records).")
            
    except Exception as e:
        logger.error(f"Sync Failed: {e}")

if __name__ == "__main__":
    print("=" * 50)
    print("TALLY BACKGROUND SYNC WORKER")
    print("=" * 50)
    run_sync()
