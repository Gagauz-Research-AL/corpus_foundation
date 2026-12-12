docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/initial_etl_raw_corpus/ tmp/
robocopy "tmp" ../ /e /xd build_utils
powershell Remove-Item "tmp" -Force -Recurse

docker build -t text-ingest:latest -f Docker.ingest ../../

docker container stop text-ingest
docker container rm text-ingest
docker run -d -v "../../raw_pdfs/:/workspace/persistent-memory/pdfs/" --name text-ingest text-ingest
docker wait text-ingest > nul
docker cp text-ingest:/workspace/persistent-memory/output/. output/
