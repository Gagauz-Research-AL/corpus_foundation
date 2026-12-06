docker cp DO-NOT-DELETE-Opencode:workspace/text-tagger text-tagger
rmdir  /s /q "text-tagger\__pycache__"

del "text-tagger\RUN.bat"
robocopy "text-tagger" . /e /xd .git
powershell Remove-Item "text-tagger" -Force -Recurse



docker stop text-tagger-container
docker container rm text-tagger-container 
docker build -t text-tagger . && docker run -p 8080:8080 --name text-tagger-container -v text-tagger-data:/data -e BACKLOG_DB=/data/backlog.sqlite3 text-tagger
