import kenlm
import sentencepiece as spm
import os
import json
import re

def load_corpus():
  js_obj = json.load(open("deromanised_corpus.json", "r", encoding="utf-8"))

  accumulator = []
  
  for file in js_obj["files"]:
    for page in file["pages"]:
      sentences = re.split(r"(?<=\.|!|\?)\s*(?=[A-ZÄÜÖÇŢŞ]+)", page["text"].strip())
      
      sentences = [sent for sent in sentences if len(sent) > 10]
      print(f"Extracted {len(sentences)} from {file['file_name']} - {page['page_nr']}")
      accumulator.extend(sentences)

  print(f"Loaded all corpus: {accumulator[:10]} | {len(accumulator)}")
  return accumulator
      

def train_kenlm(data, sp_model, arpa_path="model.arpa", bin_path="model.bin"):
    """Tokenizes data with SentencePiece and trains a KenLM model."""
    tokenized_file = "tokenized_temp.txt"
    with open(tokenized_file, "w", encoding="utf-8") as f:
        for line in data:
            # KenLM needs space-separated tokens
            tokens = sp_model.encode_as_pieces(line)
            f.write(" ".join(tokens) + "\n")
    
    # Executing external KenLM binaries (lmplz and build_binary)
    # Note: These must be installed on your system path
    os.system(f"kenlm/build/bin/lmplz -o 3 < {tokenized_file} > {arpa_path} --discount_fallback")
    os.system(f"kenlm/build/bin/build_binary {arpa_path} {bin_path}")

    print("Finished training")
    return kenlm.Model(bin_path)

def perplexity_score(new_sentences, sp_model, klm_model, threshold=500.0):
    """Scores new data and keeps only low-perplexity sentences."""
    # cleaned_corpus = []
    
    print(f"{'Sentence':<50} | {'Perplexity':<10} | {'Action'}")
    print("-" * 75)
    
    for sent in new_sentences:
        tokenized = " ".join(sp_model.encode_as_pieces(sent))
        # Lower perplexity = the model 'recognizes' the patterns better
        ppl = klm_model.perplexity(tokenized)
        print(f"perplexity: {ppl}")
      
        # if ppl < threshold:
        #     cleaned_corpus.append(sent)
        #     status = "KEEP"
        # else:
        #     status = "DROP"
            
        # print(f"{sent[:48]:<50} | {ppl:<10.2f} | {status}")
        
    # return cleaned_corpus
  

data = load_corpus() #["hi there", "big news around the block", "something something darkside"]
sp = spm.SentencePieceProcessor(model_file="tokenizer/gagauz_slm_root.model")

#ken_lm_model = train_kenlm(data, sp)  
#perplexity_score(["some new stuff, oy vey, oy vay"], sp, ken_lm_model) #kenlm.Model("model.bin"))
perplexity_score(["Zaman hayır olsun eşeklar.",  'Mavi-sarı-kırmızı renkli bayrak varsa, gagauz dilin dä şansı var.'.lower(), "Buna ziua Moldova"], sp, kenlm.Model("model.bin"))