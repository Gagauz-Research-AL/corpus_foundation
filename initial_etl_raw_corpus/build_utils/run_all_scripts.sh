#!/bin/bash
echo "Starting text ingestion pipeline..."

python3 mark_files.py --directory persistent-memory/pdfs/
python3 extract_text.py
python3 dehyphenise.py
python3 deromanise.py
python3 labelstudio_export.py

mv registry.json persistent-memory/output/registry.json
mv raw_corpus.json persistent-memory/output/raw_corpus.json
mv dehyphenised_corpus.json persistent-memory/output/dehyphenised_corpus.json
mv dehyphenised_failed.json persistent-memory/output/dehyphenised_failed.json
mv deromanised_corpus.json persistent-memory/output/deromanised_corpus.json
mv labelstudio_import.json persistent-memory/output/labelstudio_import.json

echo "Pipeline sequence finished."
read -p "Please copy the generated corpus for downstream processing. (/persistent-memory/output/labelstudio_import.json)"
