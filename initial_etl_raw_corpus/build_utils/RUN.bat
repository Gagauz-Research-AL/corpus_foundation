if exist "%~dp0pre_run.local.bat" call "%~dp0pre_run.local.bat"

docker build -t text-ingest:latest -f Docker.ingest ../../

docker container stop text-ingest
docker container rm text-ingest
docker run -d -v "../../raw_pdfs/:/workspace/persistent-memory/pdfs/" --name text-ingest text-ingest
docker wait text-ingest > nul
docker cp text-ingest:/workspace/persistent-memory/output/. output/
