// Generates a fresh reading passage each session: enough sentences for about a
// minute of speech, shuffled so no two sessions read the same thing. The booth
// sends the whole passage as one clip.

const BANK = [
  "The morning light slipped through the curtains and painted the floor a pale gold.",
  "She counted the coins twice before handing them across the worn wooden counter.",
  "Rain drummed on the tin roof while the kettle whistled in the quiet kitchen.",
  "He promised to call at seven, but the clock had already crept past nine.",
  "A single sparrow hopped along the fence, pausing to tilt its curious head.",
  "The old map showed a river that no longer ran where the valley had shifted.",
  "We laughed until our sides ached at the story about the runaway umbrella.",
  "Fifty rand was all it took to buy a loaf, a candle, and a box of matches.",
  "The train pulled away slowly, and the platform emptied into a grey afternoon.",
  "Her voice carried across the hall, warm and clear, steadying every nervous heart.",
  "Somewhere beyond the hills a dog barked twice, then the night fell silent again.",
  "The recipe called for three eggs, a pinch of salt, and a great deal of patience.",
  "Children chased the ball across the field, their shouts bright against the dusk.",
  "I remember the smell of the sea long before I could see the water itself.",
  "The lecture ran long, yet nobody left, held fast by the speaker's quiet wit.",
  "A crack of thunder rolled over the township just as the lights flickered out.",
  "He folded the letter carefully, as if the paper itself might remember his words.",
  "The market opened at dawn, loud with bargains, spice, and the clang of trolleys.",
  "Numbers like twelve, thirty, and ninety-nine tripped easily off her practised tongue.",
  "The garden had gone wild, but the roses, stubborn and red, still climbed the wall.",
  "We walked the long way home to watch the streetlights blink on one by one.",
  "His grandmother told the same tale every winter, and every winter it felt new.",
  "The phone buzzed on the table, skittering a little closer to the edge each time.",
  "Under the bridge the water moved slow and dark, carrying leaves toward the bay.",
  "She wrote her name in the dust on the window, then wiped it clean and smiled.",
  "The engine coughed, caught, and finally settled into a low and steady hum.",
  "Across the room the clock ticked, patient and sure, measuring the quiet evening.",
  "They shared one orange between the four of them and swore it was the sweetest ever.",
  "A kind word, offered at the right moment, can change the shape of a whole day.",
  "The path forked at the big tree, and we chose the one that climbed toward the sun.",
];

// Rough speaking rate: about 2.4 words per second (~145 words per minute).
const WORDS_PER_SECOND = 2.4;

function wordCount(s) {
  return s.trim().split(/\s+/).length;
}

export function generatePassage(targetSeconds = 70) {
  const targetWords = Math.round(targetSeconds * WORDS_PER_SECOND);
  const pool = BANK.slice();
  // Fisher-Yates shuffle.
  for (let i = pool.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [pool[i], pool[j]] = [pool[j], pool[i]];
  }
  const chosen = [];
  let words = 0;
  for (const sentence of pool) {
    chosen.push(sentence);
    words += wordCount(sentence);
    if (words >= targetWords) break;
  }
  return chosen.join(" ");
}
