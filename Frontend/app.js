const videoSubject = document.querySelector("#videoSubject");
const aiModel = document.querySelector("#aiModel");
const g4fmodel = document.querySelector("#g4fm");
const voice = document.querySelector("#voice");
const paragraphNumber = document.querySelector("#paragraphNumber");
const youtubeToggle = document.querySelector("#youtubeUploadToggle");
const useMusicToggle = document.querySelector("#useMusicToggle");

const customPrompt = document.querySelector("#customPrompt");
const generateButton = document.querySelector("#generateButton");
const cancelButton = document.querySelector("#cancelButton");
const outvid = document.querySelector("#outvid");
const mslang = document.getElementById("mslang");
const microsoftvoice = document.getElementById("microsoftvoice");
const tiktokvoice = document.getElementById("tiktokvoice");
const AudioLibrary = document.getElementById("audiolibrary");
const AudioLibraryTable = document.getElementById("audiolibrarytable");
const advancedOptionsToggle = document.querySelector("#advancedOptionsToggle");
const bgSong = document.getElementById("bgSong");
const PlayerSelector = document.getElementById("songplayer");
let currentTTS = "microsoft";
let videoformat = "portrait";

var lastMessage = "";
var script = "";
function insertScriptText(elem, data) {
	const textareaElem = document.createElement("textarea");
	textareaElem.classList.add(
		"border-2",
		"border-blue-300",
		"p-2",
		"rounded-md",
		"focus:outline-none",
		"focus:border-blue-500"
	);
	textareaElem.rows = 8;
	textareaElem.value = data;
	elem.appendChild(textareaElem);
}
function playVoiceover(elem) {
	const player = document.createElement("audio");
	player.controls = "controls";
	player.src = "../Frontend/ttsoutput.mp3";
	elem.appendChild(player);
}

function checkForMessages() {
	fetch("/check_messages")
		.then((response) => response.json())
		.then((data) => {
			if (data !== lastMessage) {
				const msgDiv = document.getElementById("message");
				const stdOut = document.getElementById("stdout");
				if (!data.startsWith("Script text")) {
					msgDiv.innerHTML += data + "<br/>";
				}
				if (data.startsWith("Script text:")) {
					data = data.replace("Script text: ", "");
					if (data !== script) {
						script = data;
						insertScriptText(stdout, script);
					}
				}
				if (data.startsWith("Audio generation")) {
				  playVoiceover(stdOut);
				}
				lastMessage = data;
			}
		});
}

function listFreeModels() {
	if (aiModel.value === "g4f") {
		g4fmodel.classList.remove("hidden");
		g4fmodel.innerHTML = "";
		fetch("/g4f-models")
			.then((response) => response.json())
			.then((data) => {
				data.forEach((item, index) => {
					let option = document.createElement("option");
					option.text = item;
					option.value = item;
					if (index === 0) {
						option.setAttribute("selected", "selected");
					}
					g4fmodel.appendChild(option);
				});
			});
	} else {
		g4fmodel.innerHTML = "";
		g4fmodel.classList.add("hidden");
	}
}

document.addEventListener("DOMContentLoaded", () => {
	listFreeModels();
	aiModel.addEventListener("change", listFreeModels);
});

advancedOptionsToggle.addEventListener("click", () => {
	// Change Emoji, from ▼ to ▲ and vice versa
	const emoji = advancedOptionsToggle.textContent;
	advancedOptionsToggle.textContent = emoji.includes("▼")
		? "Show less Options ▲"
		: "Show Advanced Options ▼";
	const advancedOptions = document.querySelector("#advancedOptions");
	advancedOptions.classList.toggle("hidden");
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
	cancelButton.classList.add("hidden");

	// Enable generate button
	generateButton.disabled = false;
	generateButton.classList.remove("hidden");
};

const generateVideo = () => {
	// Check for messages every second
	const msgInterval = setInterval(checkForMessages, 1000);
	console.log("Generating video...");
	// Disable button and change text
	generateButton.disabled = true;
	generateButton.classList.add("hidden");
	outvid.classList.add("hidden");

	// Show cancel button
	cancelButton.classList.remove("hidden");

	// Get values from input fields
	const videoSubjectValue = videoSubject.value;
	const aiModelValue = aiModel.value;
	const g4fmodelValue = g4fmodel.value;
	const voiceValue =
		currentTTS == "tiktok"
			? tiktokvoice.value
			: currentTTS == "microsoft"
			? microsoftvoice.value
			: currentTTS == "gemini"
			? document.getElementById("geminivoice").value
			: "Oops..error";
	const paragraphNumberValue = paragraphNumber.value;
	const youtubeUpload = youtubeToggle.checked;
	const useMusicToggleState = useMusicToggle.checked;
	const bgSongValue = bgSong.value;
	const customPromptValue = customPrompt.value;
	const subtitlesPosition =
		document.querySelector("#subtitlesPosition").value;

	const url = "api/generate";

	// Construct data to be sent to the server
	const data = {
		videoSubject: videoSubjectValue,
		aiModel: aiModelValue,
		g4fmodel: g4fmodelValue,
		ttsengine: currentTTS,
		voice: voiceValue,
		format: videoformat,
		paragraphNumber: paragraphNumberValue,
		automateYoutubeUpload: youtubeUpload,
		useMusic: useMusicToggleState,
		bgSong: bgSongValue,
		subtitlesPosition: subtitlesPosition,
		customPrompt: customPromptValue
	};

	// Send the actual request to the server
	fetch(url, {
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

			generateButton.disabled = false;
			generateButton.classList.remove("hidden");
			cancelButton.classList.add("hidden");
			outvid.classList.remove("hidden");
			outvid.src = data.data;
			clearInterval(msgInterval);
		})
		.catch((error) => {
			alert("An error occurred. Please try again later.");
			console.log(error);
		});
};

generateButton.addEventListener("click", generateVideo);
cancelButton.addEventListener("click", cancelGeneration);

videoSubject.addEventListener("keyup", (event) => {
	if (event.key === "Enter") {
		generateVideo();
	}
});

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
function getformat(e) {
	videoformat = e.id;
	console.log(videoformat);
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

document.addEventListener("DOMContentLoaded", () => {
	msft_voice("en");
	mslang.addEventListener("input", () => {
		msft_voice(mslang.value);
	});
});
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

	// inside DOMContentLoaded

	const ArtistSelector = document.getElementById("artist");
	const TitleSelector = document.getElementById("songtitle");
	const MoodSelector = document.getElementById("mood");
	const GenreSelector = document.getElementById("genre");
	const InstrumentSelector = document.getElementById("instrument");
	const RandomArtistSelector = document.getElementById("randomArtist");
	const RandomTitleSelector = document.getElementById("randomTitle");
	const RandomMoodSelector = document.getElementById("randomMood");
	const RandomGenreSelector = document.getElementById("randomGenre");
	const RandomInstrumentSelector =
		document.getElementById("randomInstrument");
	bindRandomToggles([
		[RandomArtistSelector, ArtistSelector],
		[RandomTitleSelector, TitleSelector],
		[RandomMoodSelector, MoodSelector],
		[RandomGenreSelector, GenreSelector],
		[RandomInstrumentSelector, InstrumentSelector]
	]);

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
	grabRandomSong(bgSong, PlayerSelector);
});
