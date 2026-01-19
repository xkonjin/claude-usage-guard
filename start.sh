#!/bin/bash
# Start Claude Usage Guard

cd "$(dirname "$0")"

# Create data directory if needed
mkdir -p data

# Run the service
exec python3 -m src.main "$@"
