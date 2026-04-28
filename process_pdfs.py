import os
import fitz

try:
    from fitz import client as pyMupdfClient
except ImportError:
    import fitz as pyMupdfClient

import json


def find_all_pdfs(directory: str):
    """
    Simple, side-effect free function that finds all PDFs.
    Does NOT know about skip registry or registry file.
    """
    pdf_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.lower().endswith('.pdf'):
                pdf_files.append(os.path.join(root, file))
    return pdf_files


def get_unprocessed_pages(file_path: str, text_threshold: int = 300,
                          skip_pages: set = None):
    """
    Find pages that need processing on this specific file.
    Uses skip_pages set to exclude certain pages from being marked unprocessed.
    Fails fast - will raise an exception on any PDF reading error instead of returning empty array.
    """
    if skip_pages is None:
        skip_pages = set()
    
    unprocessed_pages = []
    
    doc = pyMupdfClient.Document(str(file_path))
    
    # enumerate gives us page numbers starting at 0
    for page_num, page in enumerate(doc):
        text = page.get_text()
        text_count = len(text)
        # If page is in skip_pages, skip it entirely
        if page_num in skip_pages:
            continue
        # text_count == 0 or text_count <= threshold -> mark as unprocessed
        if text_count <= text_threshold:
            unprocessed_pages.append(page_num)
    
    doc.close()
    
    return unprocessed_pages


def load_skip_registry(skip_file_path: str):
    """
    Load skip registry from JSON file.
    Returns a set of (filename, page_num) tuples to skip.
    Fails fast if file doesn't exist or can't be read.
    """
    skip_registry = []
    
    if skip_file_path is None or not os.path.exists(skip_file_path):
        return skip_registry
    
    with open(skip_file_path, 'r', encoding='utf-8') as f:
        skip_data = json.load(f)
    for file_name, pages in skip_data.items():
        for page_num in pages:
            skip_registry.append((file_name, page_num))
    
    return skip_registry


def main():
    """
    Main entry point for processing PDF files.
    Reads skip.json if present, writes registry.json.
    Registry file is READ-ONLY output - doesn't influence execution.
    """
    directory = './raw_pdfs'
    registry_file_path = './registry.json'
    skip_file_path = './skip.json'
    text_threshold = 300
    
    # Find PDFs (side-effect free, doesn't know about registry)
    pdf_files = find_all_pdfs(directory)
    
    # Get skip registry (side-effect free)
    skip_registry = load_skip_registry(skip_file_path)
    
    if not pdf_files:
        return []
    
    # Process each PDF
    registry = {'files': []}
    
    for file_path in pdf_files:
        file_name = os.path.basename(file_path)
        entry = {
            'file_name': file_name,
            'directory': directory,
            'unprocessed_pages': []
        }
        registry['files'].append(entry)
        
        # Get pages to skip for this file
        file_skip_pages = set(page for fname, page in skip_registry 
                              if fname == file_name)
        
        # Find unprocessed pages for this file
        unprocessed_list = get_unprocessed_pages(file_path, text_threshold, file_skip_pages)
        entry['unprocessed_pages'] = unprocessed_list
    
    # Save registry (write-only operation)
    with open(registry_file_path, 'w', encoding='utf-8') as f:
        json.dump(registry, f, indent=4)
    
    return registry


if __name__ == '__main__':
    main()
