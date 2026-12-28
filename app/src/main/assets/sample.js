// Made-up records for testing the screen. The live version will receive the
// same shape of data from the song recogniser.
window.SAMPLES = [
  {
    artist: 'Marisol Vane', album: 'Amber Season', year: '1978', genre: 'Soul',
    label: 'Tidewater Records', side: 'A', seconds: 560,
    artistPhoto: 'sample/artist1.jpg', cover: 'sample/cover1.jpg',
    tracks: [
      { title: 'Golden Hour, Again', seconds: 252 },
      { title: 'Honey on the Radio', seconds: 228 },
      { title: 'Slow Burning Sun', seconds: 305 },
      { title: 'Velvet Room', seconds: 197 },
      { title: 'Say It Softly', seconds: 281 }
    ]
  },
  {
    artist: 'Noa Lind', album: 'Blue Hours', year: '1984', genre: 'Synth-pop',
    label: 'Northlight', side: 'B', seconds: 250,
    artistPhoto: 'sample/artist2.jpg', cover: 'sample/cover2.jpg',
    tracks: [
      { title: 'Neon Weather', seconds: 214 },
      { title: 'Last Train North', seconds: 246 },
      { title: 'A Much Longer Song Title to Check It Still Fits', seconds: 233 },
      { title: 'Glass City', seconds: 262 },
      { title: 'Morning Never Came', seconds: 298 }
    ]
  },
  { // no artist photo, and missing details
    artist: 'Noa Lind', album: 'Blue Hours', year: '', genre: '', label: '',
    side: 'A', seconds: 20, artistPhoto: '', cover: 'sample/cover2.jpg',
    tracks: [{ title: 'Quiet Signal', seconds: 201 }, { title: 'Undertow', seconds: 190 }]
  }
];
