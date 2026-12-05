import re
import json


_HYPHEN_CANDIDATE_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+\s*(-\s*[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+)+')
_PROPER_TERM_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]*\s*(\-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]+)+')
_PEOPLE_ORG_NAMES_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+(\s*-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+)+')
_SPECIAL_TAG_SKIP=re.compile(r'<[^>]+>')

def _dehyphenise_word_v2(candidate, unique, unique_lower, prefix="known-"):
    elem_arr = candidate.split("-")
    #print(f"processing: {elem_arr} | {candidate.replace('-', '') in unique}")
    accum = []

    start_index = 0
    while start_index < len(elem_arr):
        #print(f"remaining: {elem_arr[start_index:]}")
        last_good_word = ""
        cache = ""
        last_good_index=0

        case_type = None

        for idx, elem in enumerate(elem_arr[start_index:]):
            cache += elem
            #print(f"{cache} | {idx}")
            if cache in unique:
                last_good_word = cache
                last_good_index = idx

                case_type = "exact_case"
                #print(f"assigning: {cache} | {case_type} | {start_index + last_good_index}")

            elif cache.lower() in unique_lower:
                last_good_word = cache
                last_good_index = idx
                case_type = "lower_case"

        if last_good_word != "":
            #print(f"saving: {last_good_word} | {start_index}")
            accum.append({
                "word": last_good_word,
                "case_type": case_type,
                "is_success": True,
            })
            start_index += last_good_index + 1

        else:
            accum.append({
                "word": elem_arr[start_index],
                "is_success": False,
            })
            start_index += 1
            is_at_least_one_unknown = True

    format_known_word = lambda elem: f"<{prefix}{elem['case_type']}>" + elem["word"] + f"</{prefix}{elem['case_type']}>"
    str_accum = ""

    #print(f"Knowledge: {is_at_least_one_unknown} | {candidate}")
    for elem in accum:
        if elem["is_success"]:
            str_accum += format_known_word(elem)
        else:
            str_accum += f"<unknown>" + elem["word"] + f"</unknown>"
    
    return f"<hyphenated>{str_accum}</hyphenated>"

def dehyphenise_v2(text, unique_words, unique_words_lower, prefix):
    result_obj = {
        "text": "",
        "hyphenised": [],
        "propper_terms": []
    }
    accumulator = ""
    remaining_text = text

    while True:
        # Find the first occurrence of a tag or a candidate
        match = re.search(_HYPHEN_CANDIDATE_RE, remaining_text)
        tag_match = re.search(r'<[^>]+>', remaining_text)

        if not match:
            accumulator += remaining_text
            break
            
        if tag_match and tag_match.start() < match.start():
            # We found a tag before the candidate, skip this tag
            accumulator += remaining_text[:tag_match.end()]
            remaining_text = remaining_text[tag_match.end():]
            continue

        if (re.search(_PROPER_TERM_RE, remaining_text[match.start():match.end()]) or
              re.search(_PEOPLE_ORG_NAMES_RE, remaining_text[match.start():match.end()])):
            accumulator += remaining_text[:match.start()] + match.group()
            remaining_text = remaining_text[match.end():]
            result_obj["propper_terms"].append(match.group())
        else:
            processed = _dehyphenise_word_v2(match.group(), unique_words, unique_words_lower, prefix)
            accumulator += remaining_text[:match.start()] + processed
            remaining_text = remaining_text[match.end():]
            result_obj["hyphenised"].append(processed)

    result_obj["text"] = accumulator
    return result_obj

# print(_dehyphenise_word_v2(["w","or", "d", "1", "wo", "rd4", "word2", "word3"],
#                            set(["Word", "Word1", "Word2"]),
#                            set(["word", "word1", "word2"])))


#print(dehyphenise_v2("hello there word-a-wor-db w-or-d-a-wo-rdd-wordb-wordc asda wo-rda Michael-Jackson",
#print(dehyphenise_v2("hello there word-a-wor-db Michael-Jackson <hyphen-ated><h-1>word</h-1></hyphen-ated>",
#                           set(["Word", "worda", "Wordb"]),
#                           set(["word", "worda", "wordb"]),
#                            "known-auto-"))