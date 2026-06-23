import sentencepiece as spm
import json
import math


def analyze_sentence_tokens(sentence, sentence_piece) -> dict:
    text = sentence.strip()
    if not text:
        raise ValueError("Sentence must contain non-empty text")

    # Single call to get the ground truth sequence score
    batch_results = sentence_piece.sample_encode_and_score_as_pieces(text)
    if not batch_results or not batch_results[0]:
        raise ValueError("Model returned empty encoding")

    # The result is [([pieces], total_log_prob)]
    batch_pieces, seq_log_prob = batch_results[0]
    
    tokens = []
    for piece in batch_pieces:
        # Get the independent probability of this piece (P(piece))
        res = sentence_piece.sample_encode_and_score_as_pieces(piece)
        log_prob = res[0][1] if res else 0.0
        
        safe_log = max(-700, min(700, log_prob))
        prob = math.exp(safe_log)

        tokens.append({
            'piece': piece,
            'id': sentence_piece.piece_to_id(piece),
            'score': round(safe_log, 4),
            'prob': round(prob, 6),
            'type': 'independent_token_prob'
        })

    probs = [t['prob'] for t in tokens]
    
    # Only the true_sequence_probability is mathematically contextual
    aggregated = {
        'mean_independent_prob': round(sum(probs) / len(probs), 6) if probs else 0.0,
        'min_independent_prob': round(min(probs), 6) if probs else 0.0,
        'max_independent_prob': round(max(probs), 6) if probs else 0.0,
        'true_sequence_probability': round(math.exp(seq_log_prob), 6),
        'total_log_prob': round(seq_log_prob, 4),
        'total_token_count': len(tokens),
        'composition': ' + '.join([repr(p) for p in batch_pieces])
    }

    return {'tokens': tokens, 'aggregated': aggregated}


def output_summary(sentence, sentence_piece) -> str:
    analysis = analyze_sentence_tokens(sentence, sentence_piece)
    tokens, agg = analysis['tokens'], analysis['aggregated']

    lines = [
        f"Sentence: {repr(sentence)}",
        f"Tokens: {agg['total_token_count']}",
        f"Mean Independent Prob: {agg['mean_independent_prob']:.6f}",
        f"Prob Range: {agg['min_independent_prob']:.6f} - {agg['max_independent_prob']:.6f}",
        "",
        "Token Independent Probabilities (P(token)):",
        "-" * 70
    ]

    for t in tokens:
        lines.append(f"  {repr(t['piece']):<15} id={t['id']:>6} score={t['score']:>8.4f} prob={t['prob']:.6f}")

    return "\n".join(lines)


def _get_user_input() -> str:
    DEFAULT = 'dilindä konyuş Moldova'
    print("\n" + "="*60 + f"\n  ENTER GAGAUZ TEXT\n" + "="*60)
    try:
        inp = input("  Sentence: ").strip()
        return inp if inp else DEFAULT
    except EOFError:
        return DEFAULT


def test():
    SP_MODEL_PATH = 'gagauz_slm_root.model'
    sp = spm.SentencePieceProcessor(model_file=SP_MODEL_PATH)

    try:
        sentence = _get_user_input()
        result = analyze_sentence_tokens(sentence, sp)
        
        print("\n" + "="*60 + "\n=== ANALYSIS RESULTS\n" + "="*60)
        print(output_summary(sentence, sp))
        print("\n" + "="*60 + "\n=== JSON OUTPUT\n" + "="*60)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print("\n" + "="*60 + "\n=== ACTUAL SEQUENCE PROBABILITY (P(seq))\n" + "="*60)
        print(f"\n  P(sequence) = {result['aggregated']['true_sequence_probability']:.6f}")
        print(f"  log_prob = {result['aggregated']['total_log_prob']:.4f}")

    except Exception as e:
        print(f"\n  Error: {e}")

if __name__ == "__main__":
    test()