/**
 * Sample student views for the shared demo question "Solve x² = 6x", in English and Hinglish, for "See a sample".
 * Part of: graph (sample student projections for the UI). Talks to api.ts, whose sample mode starts from these views
 * and answers events with them; nothing here is sent anywhere.
 * The notebook page: L1 "x² = 6x"; L2 "x² − 6x = 0", crossed out; margin note M1 "÷x both sides"; L3 "x = 6".
 * Like the student projection (IMPLEMENTATION.md 13.3), each view holds only the question, the student's own lines,
 * tentative interpretations, statuses the student may see and the actions open now. It holds no reference answers,
 * no answer keys, no hidden verdicts, no hypotheses or Grip, and no future steps.
 * The wording stands in for what the server sends in the session's language (backend/data/templates.yaml); it avoids
 * gendered verb forms, as the templates do. The maths is the same in both languages.
 */
import type { CardAsk, IntentView, Language, NodeView, StudentView } from '../api'

const QUESTION = { text: 'Solve x² = 6x' }

/** One card's sample wording: its title, the first interpretation, and the revised one used after "Not quite". */
type CardWording = { title: string; intent: string; revised: string }

/** The three cards' wording in each language. */
const WORDING: Record<Language, Record<'n1' | 'n2' | 'n3', CardWording>> = {
  english: {
    n1: { title: 'Understand the question', intent: 'I want every value that works.', revised: 'I wanted to find the value of x.' },
    n2: { title: 'Cancel a common factor', intent: 'I divided both sides by x to simplify.', revised: 'I cancelled x on both sides.' },
    n3: { title: 'State the result', intent: 'I thought this was the solution.', revised: 'I wrote down the value of x I got.' },
  },
  hinglish: {
    n1: { title: 'Sawaal samajhna', intent: 'Mujhe har woh value chahiye jo sahi baithe.', revised: 'Mujhe x ki value nikalni thi.' },
    n2: {
      title: 'Common factor cancel karna',
      intent: 'Maine simplify karne ke liye dono taraf x se divide kiya.',
      revised: 'Maine dono taraf se x cancel kiya.',
    },
    n3: { title: 'Result likhna', intent: 'Mujhe laga yahi solution hai.', revised: 'Mujhe x ki jo value mili, woh likhi.' },
  },
}

/** A card question offering all three replies. */
function askAll(nodeId: string): CardAsk {
  return { move_id: `${nodeId}-intent-1`, type: 'CONFIRM_INTENT', actions: ['confirm', 'not_quite', 'unsure'] }
}

/** A first, not-yet-answered interpretation. */
function tentative(text: string): IntentView {
  return { text, status: 'pending', proposal: null, revision: 1 }
}

/** An interpretation the student has confirmed (used in the replay sample). */
function confirmed(text: string): IntentView {
  return { text, status: 'confirmed', proposal: null, revision: 2 }
}

/** The crossed-out line, kept as evidence off the main route. Never coloured: it is evidence, not a verdict. */
const CROSSED_OUT: NodeView = {
  id: 'a1',
  branch: 'abandoned',
  title: null,
  lines: [{ id: 'L2', text: 'x² − 6x = 0', mark: 'crossed_out' }],
  source_ids: ['L2'],
  depends_on: ['n1'],
  intent: null,
  status: null,
  ask: null,
}

/** The sample views and wording for one language. */
export type SampleViews = {
  /** The map as first built: neutral cards, each asking whether it describes the student's approach. */
  map: StudentView
  /**
   * Trying again, later in the session: step 1 is the last safe step and new lines go under it; step 2 is the turning
   * point (shown only because discovery has happened by now); step 3 is based on the earlier result. The original
   * cards and the crossed-out line are unchanged.
   */
  replay: StudentView
  /**
   * Revised wordings for the "Not quite" path, one per card. Like server data, a wording is not in any view until the
   * student says what they meant; the sample responder in api.ts then puts it in that card's intent as a proposal,
   * shown for the student to confirm. It is fixed sample text, not a reading of what the student typed.
   */
  revisedWording: Readonly<Record<string, string>>
}

/** Builds the sample views in one language. */
export function sampleViews(language: Language): SampleViews {
  const words = WORDING[language]
  const map: StudentView = {
    session_id: 'sample',
    version: 1,
    phase: 'MAP',
    question: QUESTION,
    graph: {
      revision: 1,
      nodes: [
        {
          id: 'n1',
          branch: 'original',
          title: words.n1.title,
          lines: [{ id: 'L1', text: 'x² = 6x', mark: 'main' }],
          source_ids: ['L1'],
          depends_on: [],
          intent: tentative(words.n1.intent),
          status: null,
          ask: askAll('n1'),
        },
        CROSSED_OUT,
        {
          id: 'n2',
          branch: 'original',
          title: words.n2.title,
          // The card shows the margin note, the only written trace of this step; the step links L1 to L3.
          lines: [{ id: 'M1', text: '÷x both sides', mark: 'margin' }],
          source_ids: ['L1', 'M1', 'L3'],
          depends_on: ['n1'],
          intent: tentative(words.n2.intent),
          status: null,
          ask: askAll('n2'),
        },
        {
          id: 'n3',
          branch: 'original',
          title: words.n3.title,
          lines: [{ id: 'L3', text: 'x = 6', mark: 'main' }],
          source_ids: ['L3'],
          depends_on: ['n2'],
          intent: tentative(words.n3.intent),
          status: null,
          ask: askAll('n3'),
        },
      ],
    },
    pending_move: null,
  }

  const replay: StudentView = {
    session_id: 'sample',
    version: 7,
    phase: 'REPLAY',
    question: QUESTION,
    graph: {
      revision: 1,
      nodes: [
        {
          id: 'n1',
          branch: 'original',
          title: words.n1.title,
          lines: [{ id: 'L1', text: 'x² = 6x', mark: 'main' }],
          source_ids: ['L1'],
          depends_on: [],
          intent: confirmed(words.n1.intent),
          status: 'last_safe',
          ask: null,
        },
        CROSSED_OUT,
        {
          id: 'n2',
          branch: 'original',
          title: words.n2.title,
          lines: [{ id: 'M1', text: '÷x both sides', mark: 'margin' }],
          source_ids: ['L1', 'M1', 'L3'],
          depends_on: ['n1'],
          intent: confirmed(words.n2.intent),
          status: 'turning_point',
          ask: null,
        },
        {
          id: 'n3',
          branch: 'original',
          title: words.n3.title,
          lines: [{ id: 'L3', text: 'x = 6', mark: 'main' }],
          source_ids: ['L3'],
          depends_on: ['n2'],
          intent: confirmed(words.n3.intent),
          status: 'based_on_earlier',
          ask: null,
        },
      ],
    },
    pending_move: { id: 'replay-1', type: 'REPLAY', target_node: 'n1' },
  }

  const revisedWording = { n1: words.n1.revised, n2: words.n2.revised, n3: words.n3.revised }
  return { map, replay, revisedWording }
}
