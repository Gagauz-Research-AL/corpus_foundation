if exist "%~dp0pre_run.local.bat" call "%~dp0pre_run.local.bat"

cd..
python ../initial_etl_raw_corpus/labelstudio_export.py --input ../initial_etl_raw_corpus/deromanised_corpus.json --output ../initial_etl_raw_corpus/labelstudio_import.json
copy ..\initial_etl_raw_corpus\labelstudio_import.json deps/labelstudio_import.json

cd build_utils

docker build -f ../ranker_server_files\Dockerfile.ranker -t gagauz-ranker:latest ./../

docker rm -f gagauz-ranker >nul 2>&1
docker run -d --name gagauz-ranker -p 9090:9090 --env-file ../ranker_server_files\.env -e LABEL_STUDIO_URL=http://host.docker.internal:8081 -v ranker_projects:/workspace/ranker_projects gagauz-ranker:latest
