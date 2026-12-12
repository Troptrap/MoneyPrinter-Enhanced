const generateAButton = document.querySelector("#generateAButton");
const cancelAButton = document.querySelector("#cancelAButton");
const mslang = document.getElementById("mslang");
const microsoftvoice = document.getElementById("microsoftvoice");
const tiktokvoice = document.getElementById("tiktokvoice");
const AudioLibrary = document.getElementById("audiolibrary");
const AudioLibraryTable = document.getElementById("audiolibrarytable");
const bgSong = document.getElementById("bgSong");
const PlayerSelector = document.getElementById("songplayer");
const ArtistSelector = document.getElementById("artist");
const TitleSelector = document.getElementById("songtitle");
const MoodSelector = document.getElementById("mood");
const GenreSelector = document.getElementById("genre");
const InstrumentSelector = document.getElementById("instrument");
const RandomArtistSelector = document.getElementById("randomArtist");
const RandomTitleSelector = document.getElementById("randomTitle");
const RandomMoodSelector = document.getElementById("randomMood");
const RandomGenreSelector = document.getElementById("randomGenre");
const RandomInstrumentSelector = document.getElementById("randomInstrument");

const sample = document.getElementById("sample");
const sampleInner = document.getElementById("sample-inner");
const samplePlayer = document.getElementById("sample-player");
const showSample = document.getElementById("show-sample");
const playSample = document.getElementById("play-sample");
const textareaElem = document.getElementById("script-text");
const back = document.getElementById("back-script");
const forward = document.getElementById("forward-media");
let currentTTS = "microsoft";
let sampleShow = false;

function showHideSample() {
	if (!sampleShow) {
		sampleShow = true;
		sampleInner.classList.remove("hidden");
		showSample.innerHTML = "Hide sample";
	} else {
		sampleShow = false;
		sampleInner.classList.add("hidden");
		showSample.innerHTML = "Listen sample";
	}
}

function populateScript() {
	fetch("script.json")
		.then((response) => response.json())
		.then((data) => {
			console.log(data);
			Object.keys(data).forEach((item) => {
				const text = data[item].text;
				textareaElem.insertAdjacentHTML("beforeend", `<p>${text}</p>`);
			});
		});
}

function sampleVoice() {
	const sampleText = document.getElementById("sample-text").innerText;
	const voiceValue =
		currentTTS == "tiktok"
			? tiktokvoice.value
			: currentTTS == "microsoft"
			? microsoftvoice.value
			: currentTTS == "gemini"
			? document.getElementById("geminivoice").value
			: "Oops..error";
	const data = {
		script: sampleText,
		ttsengine: currentTTS,
		voice: voiceValue
	};

	// Send the actual request to the server
	fetch("/generate-sample", {
		method: "POST",
		body: JSON.stringify(data),
		headers: {
			"Content-Type": "application/json",
			Accept: "application/json"
		}
	})
		.then((response) => response.json())
		.then((data) => {
			console.log(data);
			samplePlayer.src =
				"../Frontend/sample.mp3?cb=" + new Date().getTime();
		})
		.catch((error) => {
			alert("An error occurred. Please try again later.");
			console.log(error);
		});
}

function getengine(e) {
	currentTTS = e.id;
	if (currentTTS == "microsoft") {
		tiktokvoice.classList.add("hidden");
		microsoftvoice.classList.remove("hidden");
		mslang.classList.remove("hidden");
		langlist.classList.remove("hidden");
	}
	const geminivoice = document.getElementById("geminivoice");
	if (geminivoice) geminivoice.classList.toggle("hidden", currentTTS != "gemini");
	if (currentTTS == "gemini") {
		tiktokvoice.classList.add("hidden");
		microsoftvoice.classList.add("hidden");
		mslang.classList.add("hidden");
	}
	if (currentTTS == "tiktok") {
		tiktokvoice.classList.remove("hidden");
		microsoftvoice.classList.add("hidden");
		mslang.classList.add("hidden");
		langlist.classList.add("hidden");
	}
}

function msft_voice(loc) {
	fetch("microsoft_voices.json").then((response) => {
		response.json().then((data) => {
			let locales = Object.keys(data);
			microsoftvoice.innerHTML = "";
			for (const locale of locales) {
				if (locale.startsWith(loc)) {
					data[locale].forEach((v) => {
						const option = document.createElement("option");
						option.text = Object.values(v)[0];
						option.value = Object.keys(v)[0];
						microsoftvoice.appendChild(option);
					});
				}
			}
		});
	});
}

function grabAll(url) {
	return fetch(url)
		.then((response) => {
			return response.json();
		})
		.then((data) => {
			return data;
		});
}

function voiceOptions() {
	fetch("microsoft_voices.json").then((response) => {
		response.json().then((all) => {
			const langcomplete = new autoComplete({
				// API Advanced Configuration Object

				selector: "#mslang",
				placeHolder: "Your locale ..",
				data: {
					src: Object.keys(all),
					cache: true
				},
				resultsList: {
					element: (list, data) => {
						if (!data.results.length) {
							// Create "No Results" message element
							const message = document.createElement("div");
							// Add class to the created element
							message.setAttribute("class", "no_result");
							// Add message text content
							message.innerHTML = `<span>Found No Results for "${data.query}"</span>`;
							// Append message element to the results list
							list.prepend(message);
						}
					},
					maxResults: 20,
					noResults: true
				},
				resultItem: {
					highlight: true
				},
				submit: true,
				events: {
					input: {
						selection: (event) => {
							const selection = event.detail.selection.value;
							langcomplete.input.value = selection;
							mslang.dispatchEvent(new Event("input"));
						}
					}
				}
			});
		});

		const allArtists = grabAll("/songs/artists").then((all) => {
			const artistcomplete = new autoComplete({
				// API Advanced Configuration Object

				selector: "#artist",
				placeHolder: "Search for Artist...",
				data: {
					src: all,
					cache: true
				},
				resultsList: {
					element: (list, data) => {
						if (!data.results.length) {
							// Create "No Results" message element
							const message = document.createElement("div");
							// Add class to the created element
							message.setAttribute("class", "no_result");
							// Add message text content
							message.innerHTML = `<span>Found No Results for "${data.query}"</span>`;
							// Append message element to the results list
							list.prepend(message);
						}
					},
					noResults: true
				},
				resultItem: {
					highlight: true
				},
				events: {
					input: {
						selection: (event) => {
							const selection = event.detail.selection.value;
							artistcomplete.input.value = selection;
						}
					}
				}
			});
		});
		const allTitles = grabAll("/songs/titles").then((all) => {
			const titlecomplete = new autoComplete({
				// API Advanced Configuration Object

				selector: "#songtitle",
				placeHolder: "Search Titles...",
				data: {
					src: all,
					cache: true
				},
				resultsList: {
					element: (list, data) => {
						if (!data.results.length) {
							// Create "No Results" message element
							const message = document.createElement("div");
							// Add class to the created element
							message.setAttribute("class", "no_result");
							// Add message text content
							message.innerHTML = `<span>Found No Results for "${data.query}"</span>`;
							// Append message element to the results list
							list.prepend(message);
						}
					},
					noResults: true
				},
				resultItem: {
					highlight: true
				},
				events: {
					input: {
						selection: (event) => {
							const selection = event.detail.selection.value;
							titlecomplete.input.value = selection;
						}
					}
				}
			});
		});

		const allGenres = grabAll("/songs/genres").then((all) => {
			const genrecomplete = new autoComplete({
				// API Advanced Configuration Object

				selector: "#genre",
				placeHolder: "Search for Genre...",
				data: {
					src: all,
					cache: true
				},
				resultsList: {
					element: (list, data) => {
						if (!data.results.length) {
							// Create "No Results" message element
							const message = document.createElement("div");
							// Add class to the created element
							message.setAttribute("class", "no_result");
							// Add message text content
							message.innerHTML = `<span>Found No Results for "${data.query}"</span>`;
							// Append message element to the results list
							list.prepend(message);
						}
					},
					noResults: true
				},
				resultItem: {
					highlight: true
				},
				events: {
					input: {
						selection: (event) => {
							const selection = event.detail.selection.value;
							genrecomplete.input.value = selection;
						}
					}
				}
			});
		});
		const allInstruments = grabAll("/songs/instruments").then((all) => {
			const instrumentcomplete = new autoComplete({
				// API Advanced Configuration Object

				selector: "#instrument",
				placeHolder: "Search for Instrument...",
				data: {
					src: all,
					cache: true
				},
				resultsList: {
					element: (list, data) => {
						if (!data.results.length) {
							// Create "No Results" message element
							const message = document.createElement("div");
							// Add class to the created element
							message.setAttribute("class", "no_result");
							// Add message text content
							message.innerHTML = `<span>Found No Results for "${data.query}"</span>`;
							// Append message element to the results list
							list.prepend(message);
						}
					},
					noResults: true
				},
				resultItem: {
					highlight: true
				},
				events: {
					input: {
						selection: (event) => {
							const selection = event.detail.selection.value;
							instrumentcomplete.input.value = selection;
						}
					}
				}
			});
		});

		grabAll("/songs/moods").then((moods) => {
			const moodSelect = document.getElementById("mood");
			for (let mood of moods) {
				const option = document.createElement("option");
				option.text = mood;
				option.value = mood;
				moodSelect.appendChild(option);
			}
		});

		bindRandomToggles([
			[RandomArtistSelector, ArtistSelector],
			[RandomTitleSelector, TitleSelector],
			[RandomMoodSelector, MoodSelector],
			[RandomGenreSelector, GenreSelector],
			[RandomInstrumentSelector, InstrumentSelector]
		]);

		grabRandomSong(bgSong, PlayerSelector);
	});
}

const cancelGeneration = () => {
	console.log("Canceling generation...");
	// Send request to /cancel
	fetch("api/cancel", {
		method: "POST",
		headers: {
			"Content-Type": "application/json",
			Accept: "application/json"
		}
	})
		.then((response) => response.json())
		.then((data) => {
			alert(data.message);
			console.log(data);
		})
		.catch((error) => {
			alert("An error occurred. Please try again later.");
			console.log(error);
		});

	// Hide cancel button
	cancelAButton.classList.add("hidden");

	// Enable generate button
	generatAButton.disabled = false;
	generateAButton.classList.remove("hidden");
};
const generateVideoAudio = () => {
	console.log("Generating audio...");
	// Disable button and change text
	generateAButton.classList.add("hidden");
	cancelAButton.classList.remove("hidden");
	generateAButton.disabled = true;

	const voiceValue =
		currentTTS == "tiktok"
			? tiktokvoice.value
			: currentTTS == "microsoft"
			? microsoftvoice.value
			: currentTTS == "gemini"
			? document.getElementById("geminivoice").value
			: "Oops..error";
	const useMusicToggleState = useMusicToggle.checked;
	const bgSongValue = bgSong.value;

	const generateAudioUrl = "/generate-voiceover";

	// Construct data to be sent to the server
	const data = {
		script: textareaElem.innerText,
		ttsengine: currentTTS,
		voice: voiceValue,
		useMusic: useMusicToggleState,
		bgSong: bgSongValue
	};

	// Send the actual request to the server
	fetch(generateAudioUrl, {
		method: "POST",
		body: JSON.stringify(data),
		headers: {
			"Content-Type": "application/json",
			Accept: "application/json"
		}
	})
		.then((response) => response.json())
		.then((data) => {
			console.log(data);

			//alert(data.message);
			// Hide cancel button after generation is complete
		
			generateAButton.disabled = false;
			generateAButton.classList.remove("hidden");
			cancelAButton.classList.add("hidden");
			//clearInterval(msgInterval);
		})
		.catch((error) => {
			alert("An error occurred. Please try again later.");
			console.log(error);
		});
};

document.addEventListener("DOMContentLoaded", () => {
	msft_voice("en");
	populateScript();
	showSample.addEventListener("click", showHideSample);
	playSample.addEventListener("click", sampleVoice);
	back.addEventListener("click",()=>{window.location.href="/manual.html"})
	forward.addEventListener("click",()=>{window.location.href="/mediasearch.html"})
	mslang.addEventListener("input", () => {
		msft_voice(mslang.value);
	});
	generateAButton.addEventListener("click", generateVideoAudio);
	cancelAButton.addEventListener("click", cancelGeneration);

	const songFieldPairs = [
		["artist", ArtistSelector, RandomArtistSelector],
		["title", TitleSelector, RandomTitleSelector],
		["mood", MoodSelector, RandomMoodSelector],
		["genre", GenreSelector, RandomGenreSelector],
		["instrument", InstrumentSelector, RandomInstrumentSelector]
	];
	AudioLibrary.addEventListener("change", () => {
		// inside audiolibrary event
		querySongs(songFieldPairs, AudioLibraryTable);
	});
	AudioLibraryTable.addEventListener("click", (e) => {
		let url = e.target.parentNode.querySelector("input").value;
		let id = extractGoogleDriveId(url);
		showSongSpinner(PlayerSelector);
		playDownloadedSong(PlayerSelector, id, true);
	});
	useMusicToggle.addEventListener("click", () => {
		if (useMusicToggle.checked == true) {
			AudioLibrary.classList.remove("hidden");
			AudioLibraryTable.classList.remove("hidden");
			PlayerSelector.classList.remove("hidden");
			grabRandomSong(bgSong, PlayerSelector);
		} else {
			AudioLibrary.classList.add("hidden");
			AudioLibraryTable.classList.add("hidden");
			PlayerSelector.classList.add("hidden");
		}
	});
	voiceOptions();
});
