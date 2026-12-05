#!/bin/bash
echo "Starting text ingestion pipeline..."

python3 mark_files_v2.py --directory persistent-memory/pdfs/
python3 extract_text_v2.py
python3 dehyphenise_v2.py
python3 deromanise_v2.py
python3 labelstudio_export_v2.py

mv registry.json persistent-memory/output/registry.json
mv raw_corpus_v2.json persistent-memory/output/raw_corpus_v2.json
mv dehyphenised_corpus_v2.json persistent-memory/output/dehyphenised_corpus_v2.json
mv dehyphenised_failed_v2.json persistent-memory/output/dehyphenised_failed_v2.json
mv deromanised_corpus_v2.json persistent-memory/output/deromanised_corpus_v2.json
mv labelstudio_import_v2.json persistent-memory/output/labelstudio_import_v2.json

echo "Pipeline sequence finished."
read -p "Please copy the generated corpus for downstream processing. (/persistent-memory/output/labelstudio_import_v2.json)"