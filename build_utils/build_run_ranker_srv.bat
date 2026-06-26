docker cp opencode:workspace/corpus_foundation/README.md ./../

docker cp opencode:workspace/corpus_foundation/ranker_server.py ./../
docker cp opencode:workspace/corpus_foundation/ranker_server_files/services.py ./../ranker_server_files/
docker cp opencode:workspace/corpus_foundation/ranker_server_files/Dockerfile.ranker ./../ranker_server_files/
docker cp opencode:workspace/corpus_foundation/tagger_files ./../

python3 ./../labelstudio_import.json

docker build -f ../ranker_server_files\Dockerfile.ranker -t gagauz-ranker ./../
docker container stop gagauz-ranker
docker container rm gagauz-ranker
docker run -d --name gagauz-ranker -p 9090:9090 gagauz-ranker