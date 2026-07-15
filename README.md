# Internship_AI
LLM Approach AI Research Project 2

## Setup Instructions

### 1. Download the LLM Model
The repository excludes the 2.1 GB model file (`models/qwen2.5-3b-instruct-q4_k_m.gguf`) to keep the repository lightweight. To download it:

```bash
python src/download_model.py
```

### 2. Run the MCP Server
To start the Tally Offline Edge MCP Server:
```bash
python src/mcp_server.py
```
