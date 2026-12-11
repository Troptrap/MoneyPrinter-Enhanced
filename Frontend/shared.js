// Shared helpers for the audio-library UI, used by app.js (index.html)
// and manual-audio.js (manual-audio.html). Extracted verbatim from the
// duplicated code in those two files; behaviour is unchanged.
// Load this file before app.js / manual-audio.js.

const GOOGLE_DOCS_DOWNLOAD_BASE = "http://docs.google.com/uc?export=open&id=";

function extractGoogleDriveId(url) {
	return url.replace(GOOGLE_DOCS_DOWNLOAD_BASE, "");
}

function downloadSongById(id) {
	return fetch("/songs/download/" + id).then((response) => response.json());
}

function showSongSpinner(playerEl) {
	playerEl.innerHTML = `<div id="fountainG">
	<div id="fountainG_1" class="fountainG"></div>
	<div id="fountainG_2" class="fountainG"></div>
	<div id="fountainG_3" class="fountainG"></div>
	<div id="fountainG_4" class="fountainG"></div>
	<div id="fountainG_5" class="fountainG"></div>
	<div id="fountainG_6" class="fountainG"></div>
	<div id="fountainG_7" class="fountainG"></div>
	<div id="fountainG_8" class="fountainG"></div>
</div>`;
}

function showSongPlayer(playerEl, src, autoplay) {
	playerEl.innerHTML = `<audio controls${autoplay ? " autoplay" : ""}>
  <source src=${src}>
Your browser does not support the audio element.
</audio>`;
}

// Download a song by its Google Drive id and show it in the player.
// onDownloaded, when given, runs with the filename before the player
// is updated (grabRandomSong uses it to fill the hidden bgSong field).
function playDownloadedSong(playerEl, id, autoplay, onDownloaded) {
	downloadSongById(id).then((data) => {
		if (data["downloaded"] == "true") {
			const src = data["filename"];
			if (onDownloaded) {
				onDownloaded(src);
			}
			showSongPlayer(playerEl, src, autoplay);
		}
	});
}

function grabRandomSong(bgSongEl, playerEl) {
	fetch("/songs").then((response) =>
		response.json().then((data) => {
			let songs = Object.keys(data);
			let randomSong =
				songs[Math.floor(Math.random() * songs.length)];
			let song = data[randomSong];
			let id = extractGoogleDriveId(song["url"]);
			playDownloadedSong(playerEl, id, false, (src) => {
				bgSongEl.value = src;
			});
		})
	);
}

// fieldPairs: [["artist", inputEl, randomCheckboxEl], ["title", ...], ...]
// Only fields whose "random" checkbox is unchecked are sent as filters.
function querySongs(fieldPairs, tableEl) {
	let params = {};
	for (const [field, inputEl, randomEl] of fieldPairs) {
		if (randomEl.checked == false) {
			params[field] = inputEl.value;
		}
	}

	let url = new URL("/songs", window.location.href);
	url.search = new URLSearchParams(params).toString();
	fetch(url)
		.then((response) => response.json())
		.then((data) => {
			tableEl.innerHTML = "";
			for (let k of Object.keys(data)) {
				let songelem = document.createElement("tr");
				songelem.tabIndex = "0";

				let artistelem = document.createElement("td");
				artistelem.innerText = data[k]["artist"];
				songelem.appendChild(artistelem);
				let titleelem = document.createElement("td");
				titleelem.innerText = data[k]["title"];
				songelem.appendChild(titleelem);
				let moodelem = document.createElement("td");
				moodelem.innerText = data[k]["mood"];
				songelem.appendChild(moodelem);
				let genreelem = document.createElement("td");
				genreelem.innerText = data[k]["genre"];
				songelem.appendChild(genreelem);
				let urlelem = document.createElement("input");
				urlelem.type = "hidden";
				urlelem.value = data[k]["url"];
				songelem.appendChild(urlelem);

				tableEl.appendChild(songelem);
			}
		})
		.catch((error) => {
			console.error(error);
		});
}

// pairs: [[checkboxEl, fieldEl], ...] — checking a box hides its field.
function bindRandomToggles(pairs) {
	for (const [checkboxEl, fieldEl] of pairs) {
		checkboxEl.addEventListener("change", () => {
			if (checkboxEl.checked) {
				fieldEl.classList.add("hidden");
			} else {
				fieldEl.classList.remove("hidden");
			}
		});
	}
}
