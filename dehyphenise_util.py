import re
import json


_HYPHEN_CANDIDATE_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+\s*(-\s*[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+)+')
_PROPER_TERM_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]*\s*(\-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]+)+')

def _match(candidate, unique_words, unique_words_lower):
    print(f"matching: candidate {candidate}")
    if candidate in unique_words:
        return {"word": candidate, "case_type": "exact_case"}
    elif candidate.lower() in unique_words_lower:
        return {"word": candidate, "case_type": "lower_case"}
    else:
        return None

def _find_recursively(text_arr, unique_words, unique_words_lower, accumulator="", depth=0):
    # print(f'{text_arr[:10]} | {unique_words[:10]} | {accumulator[:10]} | {depth}')
    #print(f'{text_arr[:10]} | {accumulator[:10]} | {depth}')
    if accumulator == "":
        return _find_recursively(text_arr[1:], unique_words, unique_words_lower, text_arr[0], depth + 1)
    elif len(text_arr) > 0:
        match = _match(accumulator + text_arr[0], unique_words, unique_words_lower)
        if match:
            match["depth"] = depth
            return match
        else:
            match = _find_recursively(text_arr[1:], unique_words, unique_words_lower, accumulator + text_arr[0], depth + 1)
            if match:
                return match
            else:
                return _match(accumulator, unique_words, unique_words_lower)

    elif len(text_arr) == 0:
        match = _match(accumulator, unique_words, unique_words_lower)
        print(f"analyzed: {accumulator} | text_arr: {text_arr} | match: {match}")
        if match:
            match["depth"] = depth
        return match
    else:
        return None
        word1-wo-rd2-w-ord3

def _dehyphenise_word(candidate, unique_words, unique_words_lower):
    #print(f"dehyphenising: {candidate}")
    accumulator = []
    is_at_least_one_not_found = False
    candidate_array = candidate.split("-")

    return_obj = {
        "word": "",
        #"case_type":...
        "is_success": False,
    }

    index = 0
    while index < len(candidate_array):
        match_candidate = _find_recursively(candidate_array[index:], unique_words, unique_words_lower)
        print(f"analyzed: {match_candidate}")

        if match_candidate:
            accumulator.append(match_candidate["word"])
            index += match_candidate["depth"]
            return_obj["case_type"] = match_candidate["case_type"]
        else:
            accumulator.append("<not-found>" + candidate_array[index] + "</not-found>")
            is_at_least_one_not_found = True
            index += 1

    if is_at_least_one_not_found:
        str_accumulator = "<hyphenated-candidate>"

        for word in accumulator:
            if not word.startswith("<not-found>"):
                str_accumulator += "<found>" + word + "</found>"
            else :
                str_accumulator += word

        str_accumulator += "</hyphenated-candidate>"
        return_obj["word"] = str_accumulator
        return_obj["is_success"] = not is_at_least_one_not_found
        return_obj["case_type"] = None

        return return_obj
    else:
        return_obj["word"] = "".join(accumulator)
        return_obj["is_success"] = not is_at_least_one_not_found
        return return_obj

def dehyphenise(text, unique_words, unique_words_lower):
    result_obj = {
        "text": "",
        "hyphenised": [],
        "propper_terms": []
    }
    accumulator = ""
    remaining_text = text

    while True:
        match = re.search(_HYPHEN_CANDIDATE_RE, remaining_text)

        if not match:
            accumulator += remaining_text
            break
        elif re.search(_PROPER_TERM_RE, remaining_text[match.span()[0]:match.span()[1]]):
            accumulator += remaining_text[:match.span()[0]] + match.group()
            remaining_text = remaining_text[match.span()[1]:]
            result_obj["propper_terms"].append(match.group())
        else:
            #print(f'match: {match.group()} | {remaining_text}')
            processed = _dehyphenise_word(match.group(), unique_words, unique_words_lower)
            accumulator += remaining_text[:match.span()[0]] + processed["word"]
            remaining_text = remaining_text[match.span()[1]:]
            result_obj["hyphenised"].append(processed)

    result_obj["text"] = accumulator

    return result_obj


#print(_dehyphenise_word("s-om-e-wor-d-k-ek-wor-d-jora-so-me", set(["some", "word"])))
#print(_find_recursively("s-om-e-wor-d".split("-"), set(["someword"])))
#print(dehyphenise("wont stop Chisinau-Mare and Ger-cek-tan s-O-me-wor-d ke-k-so-me they won", set(["sOme", "word", "gercektan"]), set(["some","word", "gercektan"])))
#print(dehyphenise("wont stop Chisinau-Mare and Ger-cek-tan s-O-me-wor-d ke-k-so-me they won word-gercektan", set(["sOme", "word", "gercektan"]), set(["some","word", "gercektan"])))
#print(dehyphenise("word-gercektan", set(["sOme", "word", "gercektan"]), set(["some","word", "gercektan"])))


def _dehyphenise_word_v2(candidate, unique, unique_lower):
    elem_arr = candidate.split("-")
    #print(f"given: {candidate} | {elem_arr}")
    accum = []
    is_at_least_one_unknown = False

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

                if not case_type:
                    case_type = "exact_case"
                #rint(f"assigning: {cache} | {start_index + last_good_index}")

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

    format_known_word = lambda elem: f"<known-{elem['case_type']}>" + elem["word"] + f"</known-{elem['case_type']}>"
    str_accum = ""

    #print(f"Knowledge: {is_at_least_one_unknown} | {candidate}")
    if is_at_least_one_unknown:
        for elem in accum:
            if elem["is_success"]:
                str_accum += format_known_word(elem)
            else:
                str_accum += f"<unknown>" + elem["word"] + f"</unknown>"
    else:
        str_accum = "".join([elem["word"] for elem in accum])

    return f"{str_accum}"

def dehyphenise_v2(text, unique_words, unique_words_lower):
    result_obj = {
        "text": "",
        "hyphenised": [],
        "propper_terms": []
    }
    accumulator = ""
    remaining_text = text

    while True:
        match = re.search(_HYPHEN_CANDIDATE_RE, remaining_text)

        if not match:
            accumulator += remaining_text
            break
        elif re.search(_PROPER_TERM_RE, remaining_text[match.span()[0]:match.span()[1]]):
            accumulator += remaining_text[:match.span()[0]] + match.group()
            remaining_text = remaining_text[match.span()[1]:]
            result_obj["propper_terms"].append(match.group())
        else:
            processed = _dehyphenise_word_v2(match.group(), unique_words, unique_words_lower)
            accumulator += remaining_text[:match.span()[0]] + processed
            remaining_text = remaining_text[match.span()[1]:]
            result_obj["hyphenised"].append(processed)

    result_obj["text"] = accumulator

    return result_obj

# print(_dehyphenise_word_v2(["w","or", "d", "1", "wo", "rd4", "word2", "word3"],
#                            set(["Word", "Word1", "Word2"]),
#                            set(["word", "word1", "word2"])))


print(dehyphenise_v2("hello there word-a-wor-db w-or-d-a-wo-rdd-wordb-wordc asda wo-rda Michael-Jackson",
                           set(["Word", "Worda", "Wordb"]),
                           set(["word", "worda", "wordb"])))