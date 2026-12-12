docker build -t gagauz-ranker:latest -f ../ranker_server_files/Dockerfile.ranker ../.
docker image tag gagauz-ranker:latest mypersonaldockeracc/gagauz-volunteer-research-gagauz-ranker:0.4-alpha
docker push mypersonaldockeracc/gagauz-volunteer-research-gagauz-ranker:0.4-alpha
