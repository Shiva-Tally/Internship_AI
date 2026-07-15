import os
import sys
import threading
import logging
from PIL import Image, ImageDraw
import pystray
from pystray import MenuItem as item

# Add current workspace directory to Python path to ensure src modules can be imported
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import coa_cache
from src import tally_connector

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("tray_runner")

def create_icon_image(status: str = "connected") -> Image.Image:
    """Generates a 64x64 system tray icon image programmatically."""
    image = Image.new('RGBA', (64, 64), (255, 255, 255, 0))
    dc = ImageDraw.Draw(image)
    
    # Select color based on connection status
    fill_color = (46, 204, 113, 255) # Green
    if status == "disconnected":
        fill_color = (231, 76, 60, 255) # Red
    elif status == "syncing":
        fill_color = (241, 196, 15, 255) # Yellow
        
    # Draw circle boundary
    dc.ellipse([4, 4, 60, 60], fill=fill_color, outline=(44, 62, 80, 255), width=3)
    
    # Draw white letter 'T' for Tally
    dc.rectangle([26, 16, 38, 48], fill=(255, 255, 255, 255))
    dc.rectangle([16, 16, 48, 26], fill=(255, 255, 255, 255))
    
    return image

class TallyTrayApp:
    def __init__(self, port: int = 9000):
        self.port = port
        self.icon = None
        self.is_syncing = False
        
    def check_connection(self) -> bool:
        """Pings local Tally port to check status with a safe TCP socket connection."""
        import socket
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=2.0):
                return True
        except Exception as e:
            logger.warning(f"Tally connection health check failed: {str(e)}")
            return False

    def on_sync_click(self, icon: pystray.Icon):
        """Asynchronously triggers Chart-of-Accounts synchronization."""
        if self.is_syncing:
            return
            
        def run_sync():
            self.is_syncing = True
            icon.icon = create_icon_image("syncing")
            icon.title = "Tally MCP Bridge - Syncing..."
            
            try:
                # Ensure DB is initialized
                coa_cache.init_db()
                
                # Fetch data from Tally
                ledgers = tally_connector.fetch_ledgers_from_tally(self.port)
                items = tally_connector.fetch_stock_items_from_tally(self.port)
                groups = tally_connector.fetch_groups_from_tally(self.port)
                
                # Update SQLite database cache
                coa_cache.update_ledgers(ledgers)
                coa_cache.update_stock_items(items)
                coa_cache.update_groups(groups)
                coa_cache.update_sync_metadata("Default Company", len(ledgers), len(items))
                
                # Show Windows Notification balloon
                icon.notify(
                    f"Successfully synchronized {len(ledgers)} ledgers and {len(items)} stock items.",
                    title="Tally Cache Synced!"
                )
                logger.info("Fuzzy match cache synchronized successfully.")
                
            except tally_connector.TallyConnectionError as e:
                icon.notify(
                    f"Could not connect to Tally on port {self.port}. Ensure Tally is open.",
                    title="Sync Connection Error"
                )
                logger.error(f"Sync connection error: {str(e)}")
            except Exception as e:
                icon.notify(f"Sync failed: {str(e)}", title="Sync Error")
                logger.exception("Sync error")
            finally:
                self.is_syncing = False
                self.update_status(icon)

        threading.Thread(target=run_sync, daemon=True).start()

    def on_check_connection_click(self, icon: pystray.Icon):
        """Checks and displays current Tally connection state."""
        connected = self.check_connection()
        if connected:
            icon.notify(
                f"Successfully connected to TallyPrime on port {self.port}.",
                title="Tally Status: Online"
            )
        else:
            icon.notify(
                f"TallyPrime is offline on port {self.port}. Open TallyPrime and check Connectivity settings.",
                title="Tally Status: Offline"
            )
        self.update_status(icon)

    def on_status_click(self, icon: pystray.Icon):
        """Displays current cache metrics."""
        try:
            ledgers = coa_cache.get_all_ledgers()
            items = coa_cache.get_all_stock_items()
            metadata = coa_cache.get_sync_status("Default Company")
            last_sync = metadata.get("last_sync_timestamp", "Never")
            
            status_text = (
                f"Last Sync: {last_sync}\n"
                f"Cached Ledgers: {len(ledgers)}\n"
                f"Cached Items: {len(items)}"
            )
            icon.notify(status_text, title="Tally Cache Status")
        except Exception as e:
            icon.notify(f"Could not read cache: {str(e)}", title="Status Error")

    def update_status(self, icon: pystray.Icon):
        """Updates the tray icon image based on Tally online status."""
        connected = self.check_connection()
        if connected:
            icon.icon = create_icon_image("connected")
            icon.title = "Tally MCP Bridge - Connected"
        else:
            icon.icon = create_icon_image("disconnected")
            icon.title = "Tally MCP Bridge - Offline"

    def on_exit(self, icon: pystray.Icon):
        """Safely stops the system tray loop."""
        logger.info("Exiting System Tray Application...")
        icon.stop()

    def run(self):
        """Starts the pystray icon and menu loop."""
        menu = (
            item('Check Tally Connection', self.on_check_connection_click),
            item('Sync Tally Cache Now', self.on_sync_click),
            item('Show Cache Status', self.on_status_click),
            item('Exit', self.on_exit)
        )
        
        initial_status = "connected" if self.check_connection() else "disconnected"
        self.icon = pystray.Icon(
            "TallyMCPBridge", 
            create_icon_image(initial_status), 
            title="Tally MCP Bridge", 
            menu=menu
        )
        
        # Start a periodic watchdog to update connection status every 30 seconds
        def connection_watchdog():
            while self.icon.visible:
                if not self.is_syncing:
                    try:
                        self.update_status(self.icon)
                    except Exception:
                        pass
                # sleep using a loop so we exit quickly when the app stops
                for _ in range(30):
                    if not self.icon.visible:
                        break
                    time.sleep(1.0)
                    
        threading.Thread(target=connection_watchdog, daemon=True).start()
        
        logger.info("Starting System Tray Icon thread...")
        self.icon.run()

if __name__ == "__main__":
    app = TallyTrayApp()
    app.run()
