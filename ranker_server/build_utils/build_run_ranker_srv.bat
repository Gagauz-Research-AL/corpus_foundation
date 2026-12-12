docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/README.md ./../../
docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/GENERAL-PLAN.md ./../../
echo "docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/HANDOFF.md ./../"

docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/ranker_server/ranker_server.py ./../
docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/ranker_server/ranker_server_test.py ./../ranker_server_files/
docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/ranker_server/ranker_server_files/ ./../
docker cp DO-NOT-DELETE-Opencode:workspace/corpus_foundation_2/corpus_foundation/ranker_server/tests ./../

echo "docker cp opencode:workspace/corpus_foundation/labelstudio_export.py ./../"

cd..
python ../initial_etl_raw_corpus/labelstudio_export.py --input ../initial_etl_raw_corpus/deromanised_corpus.json --output ../initial_etl_raw_corpus/labelstudio_import.json
copy ..\initial_etl_raw_corpus\labelstudio_import.json  deps/labelstudio_import.json

cd build_utils

docker build -f ../ranker_server_files\Dockerfile.ranker -t gagauz-ranker:latest ./../
echo "docker container stop gagauz-ranker"
echo "docker container rm gagauz-ranker"

echo "docker run -d --name gagauz-ranker -p 9090:9090 gagauz-ranker"
echo "docker-compose -f '../ranker_server_files/Docker-compose.ranker'"
cd ../ranker_server_files
docker-compose -f Docker-compose.ranker up -d
