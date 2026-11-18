FROM python:3.11-slim

WORKDIR /workspace

# Install dependencies
RUN pip install --no-cache-dir PyMuPDF
RUN pip install --no-cache-dir sentencepiece==0.2.1

# Copy the script
COPY mark_files.py /workspace/mark_files.py

# Copy PDFs if they exist
COPY raw_pdfs/ /workspace/raw_pdfs/

# Create raw_pdfs directory if it doesn't exist
RUN mkdir -p /workspace/raw_pdfs

CMD ["python3", "/workspace/mark_files.py"]
