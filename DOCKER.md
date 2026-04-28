### To run
docker build -t corpus-base:latest .
docker run --name corpus-base corpus-base:latest
docker cp corpus-base:/workspace/registry.json registry.json