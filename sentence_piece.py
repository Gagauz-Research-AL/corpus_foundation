import sentencepiece as spm
import json
import tempfile
import os
import re

# Build corpus with proper sentence splitting
corpus_lines = []
candidate_pattern = re.compile(r'<candidate>.*?</candidate>')

def read_raw_corpus():
    with open("deromanised_corpus.json", "r", encoding='utf-8') as file:
        js_data = json.load(file)
        for file_entry in js_data["files"]:
            for page in file_entry["pages"]:
                # Remove candidate tags from text
                text = re.sub(candidate_pattern, '', page["text"])
                text = text.strip()

                if not text:
                    continue

                # Split into sentences: ends with dot, next starts with capital letter
                # Pattern: split on dots followed by space and capital letter
                sentences = re.split(r'\.\s+(?=[A-ÄÊÇIİÖŞŢÜȚȘX])', text)

                for sent in sentences:
                    sent = sent.strip()
                    if sent:
                        # Add back the dot if this sentence ended with one
                        if not sent.endswith('.'):
                            # Check if original had dot before split
                            #if text.find(sent) > 0 and text[text.find(sent)-1] == '.':
                            sent += '.'
                        corpus_lines.append(sent)

    print(f"Total sentences after splitting: {len(corpus_lines)}")

    # Check sentence lengths
    lengths = [len(s) for s in corpus_lines]
    long_sentences = sum(1 for l in lengths if l > 4192)
    print(f"Sentences longer than 4192 chars: {long_sentences}")
    print(f"Max sentence length: {max(lengths)}")

    # Write to temp file
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', delete=False) as tmp:
        for line in corpus_lines:
            tmp.write(line + "\n")
            print(f"new line:  {line}")
        tmp.flush()
        temp_name = tmp.name

    print(f"Temp file: {temp_name}")
    print(f"Training SentencePiece with {len(corpus_lines)} sentences...")
    return temp_name

def create_model(corpus_file_name):
    # Creating the model
    spm.SentencePieceTrainer.train(
        input=corpus_file_name,
        model_prefix='gagauz_slm_root',
        vocab_size=8000,  # Start with 8k for a small-medium corpus
        model_type='unigram',  # Better for linguistic roots
        character_coverage=1.0,
        byte_fallback=True,  # Handles those remaining Romanian characters
        split_by_whitespace=True,  # Keeps roots from merging across words
        user_defined_symbols=['„', '“', '«', '»', '-', '\"', '\''],  # Explicitly handle quote styles
        max_sentence_length=4192,  # Default, but explicit
    )

    print("Training complete! Model saved as gagauz_slm_root.model")
    print("Vocabulary saved as gagauz_slm_root.vocab")

    # Clean up temp file
    os.unlink(corpus_file_name)

# corpus_file_name = read_raw_corpus()
# create_model(corpus_file_name)

# Load your model
sp = spm.SentencePieceProcessor(model_file='gagauz_slm_root.model')

# Test a list of related words
# test_words = ["șkolalar", "șkoladan", "șkolaya", "șkolalarımızdan", "tutunmaa", "tutunları"]
#
# for word in test_words:
#     print(f"{word} -> {sp.encode_as_pieces(word)}")

while True:
    print("pls enter word or sentence:")
    input_str = input()

    for word in input_str.split():
        clean_word = word.encode('utf-8', 'surrogateescape').decode('utf-8', 'ignore')
        print(f"[introduced | {repr(clean_word)}]")
        print(f"{clean_word} -> {sp.encode_as_pieces(str(clean_word))}")