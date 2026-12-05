import re
import json
import requests
from enum import Enum
# import sentencepiece as spm
import math


#sp = spm.SentencePieceProcessor(model_file='gagauz_slm_root.model')


def build_n_gram_statistic(text_corpus, n_gram_len):
  def is_valid_ngram(word):
    return re.search(r"^\s*[a-zA-ZÄäÇçÊêÖöÜüŞşŢţİı]{1,}\s*$", word) != None
  
  n_gram_count = {}

  #extract count for each
  for i in range (0, len(text_corpus) - n_gram_len -1):
    n_gram = text_corpus[i: i+n_gram_len].lower().lstrip()
    if not is_valid_ngram(n_gram):
      continue
    
    next_n_gram = text_corpus[i + 1: i + n_gram_len +1].lower()
    if not is_valid_ngram(next_n_gram) or next_n_gram.startswith(" "):
      continue
    
    if not n_gram_count.get(n_gram):
      n_gram_count[n_gram] = {"candidates": {next_n_gram: 1}}
    elif not n_gram_count[n_gram]["candidates"].get(next_n_gram):
      n_gram_count[n_gram]["candidates"][next_n_gram] = 1
    else:
      n_gram_count[n_gram]["candidates"][next_n_gram] += 1

  n_gram_freq = {}

  for key in sorted(n_gram_count.keys()):
    print(f"{key} | {n_gram_count[key]['candidates']}")

  #freq
  for n_gram in n_gram_count.keys():
    next_n_gram_count = 0
    
    for next_n_gram in n_gram_count[n_gram]["candidates"].keys():
      if n_gram_freq.get(n_gram) is None:
        n_gram_freq[n_gram] = {}

      occurences = n_gram_count[n_gram]["candidates"][next_n_gram]
      n_gram_freq[n_gram][next_n_gram] = occurences
      next_n_gram_count += occurences

    for next_n_gram in n_gram_freq[n_gram].keys():
      n_gram_freq[n_gram][next_n_gram] = {
        "percentage": n_gram_freq[n_gram][next_n_gram] * 100 / next_n_gram_count,
        "count": n_gram_freq[n_gram][next_n_gram]
      }
    
  return n_gram_freq


def get_n_gram_candidates(word, n_gram_freq_dict, n_gram_len=3):
  sub_word = word[-1 * n_gram_len:]
  
  if sub_word not in n_gram_freq_dict:
    return []

  next_n_grams = []
  
  for next_n_gram in n_gram_freq_dict[sub_word].keys():
    next_n_grams.append({
      "next_n_gram": next_n_gram, 
      "percentage": n_gram_freq_dict[sub_word][next_n_gram]["percentage"],
      "count": n_gram_freq_dict[sub_word][next_n_gram]["count"]
    })

  return sorted(next_n_grams, key = lambda k: k["percentage"], reverse = True)

def _build_probability_graph():
  def load_corpus():
    text_accumulator = ""
    candidate_pattern = re.compile(r'<candidate>.*?</candidate>')
    #load corpus
    with open("../initial_etl_raw_corpus/deromanised_corpus.json", "r", encoding='utf-8') as file:
      js_data = json.load(file)
      for file_entry in js_data["files"]:
        for page in file_entry["pages"]:
          text = re.sub(candidate_pattern, '', page["text"])
          text = re.sub(r"(,|\.\s)", " ", text)
          text = text.strip()
          text_accumulator += (" " + text)
    return text_accumulator

  return build_n_gram_statistic(load_corpus(), 3)
  

def _test():
  _probability_graph = _build_probability_graph()    
                
  while True:
    print("pls enter word or sentence:")
    input_str = input()
  
    clean_word = input_str.encode('utf-8', 'surrogateescape').decode('utf-8', 'ignore')
  
    print(f"most probable next token: {list(map(lambda elem: elem['next_n_gram'], get_n_gram_candidates(clean_word, _probability_graph)))}")
_test()
