import os
import urllib.request

# Define paths
model_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")
os.makedirs(model_dir, exist_ok=True)
url = "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
dest = os.path.join(model_dir, "qwen2.5-3b-instruct-q4_k_m.gguf")

print(f"Downloading model from {url}...")
print(f"Saving to {dest}...")

def progress_hook(count, block_size, total_size):
    if total_size <= 0:
        return
    percent = min(100, int(count * block_size * 100 / total_size))
    downloaded_mb = (count * block_size) // (1024 * 1024)
    total_mb = total_size // (1024 * 1024)
    print(f"\rDownloading... {percent}% ({downloaded_mb}MB / {total_mb}MB)", end="", flush=True)

try:
    urllib.request.urlretrieve(url, dest, reporthook=progress_hook)
    print("\nDownload completed successfully!")
except Exception as e:
    print(f"\nError downloading model: {e}")
