# Start Fetch (swap list.md -> manga-clean.txt or manga-all-458.txt if desired)
python3 run.py fetch list.md -o ./OutPut \
  --torbox-check --resume \
  --torbox-key-file "./torbox.api.txt"

# Export
python3 run.py export ./OutPut \
  --batches --split-cached-batches --with-notes

# Add to TorBox — Preview (Dry Run, sends nothing)
python3 run.py submit ./OutPut

# Add to TorBox — Cached first (0 slots, 0 hourly uncached quota)
python3 run.py submit ./OutPut \
  --execute --mode cached-only --check-mylist \
  --torbox-key-file "./torbox.api.txt"

# Add to TorBox — Queue remaining uncached safely (max 50/run)
python3 run.py submit ./OutPut \
  --execute --mode queue-uncached --max-uncached 50 --check-mylist \
  --torbox-key-file "./torbox.api.txt"
