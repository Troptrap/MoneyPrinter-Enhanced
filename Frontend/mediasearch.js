document.addEventListener("DOMContentLoaded", () => {
	const pexelsvideo = document.getElementById("Pexels-Video");
	const pixabayvideo = document.getElementById("Pixabay-Video");
	const pexels = document.getElementById("Pexels-Photo");
	const pixabay = document.getElementById("Pixabay-Photo");
	const unsplash = document.getElementById("Unsplash-Photo");
	const flickr = document.getElementById("Flickr-Photo");

	const fullImageDialog = document.getElementById("full-image-dialog");
	const closeDialog = document.getElementById("close-dialog");
	const uploadBtn = document.getElementById("upload-button");
	const uploadFile = document.getElementById("upload-file");
	function uploadMedia() {
		console.log("uploadMedia function triggered");
		let data = new FormData();
		for (const file of uploadFile.files) {
			data.append("files", file);
		}

		fetch("/media-upload", {
			method: "POST",
			headers: new Headers(),
			body: data
		})
			.then((response) => response.json())
			.then((data) => {
				uploadFile.value = "";
				console.log(data);
			});
	}
	uploadBtn.addEventListener("click", uploadMedia);

	function closeFullImage() {
		const fullImage = fullImageDialog.querySelector("img");
		fullImage.remove();
		fullImageDialog.close();
	}
	closeDialog.addEventListener("click", closeFullImage);

	function removeUnusedRemote() {
		const remoteCards = document.querySelectorAll(".remote");
		remoteCards.forEach((el) => el.remove());
	}
	function fetchMediaList() {
		return fetch("media/list.json").then((response) => response.json());
	}
	function setGrabState(grab, card, grabbed) {
		if (grabbed) {
			grab.value = "Grabbed Already";
			grab.classList.remove("bg-blue-500", "hover:bg-blue-700");
			grab.classList.add("bg-black-100", "disabled", "text-yellow-700");
			card.classList.remove("remote");
			card.classList.add("local");
		} else {
			grab.value = "Grab it";
			grab.classList.add("bg-blue-500", "hover:bg-blue-700");
			card.classList.add("remote");
		}
	}
	function makeMediaCard(grabPaddingClasses) {
		let card = document.createElement("div");
		card.classList.add(
			"card",
			"border-solid",
			"border-t-8",
			"border-blue-900",
			"justify-center"
		);
		let grab = document.createElement("input");
		grab.type = "submit";
		grab.classList.add(
			"duration-100",
			"linear",
			"text-white",
			...grabPaddingClasses,
			"w-full",
			"rounded-md"
		);
		return { card, grab };
	}
	function grabMedia() {
		const elem = this;
		const card = this.parentElement;
		const url = elem.dataset.url;
		fetch("/grabmedia", {
			method: "POST",
			headers: {
				Accept: "application/json, text/plain, */*",
				"Content-Type": "application/json"
			},
			body: JSON.stringify({ url: url })
		})
			.then((response) => response.json())
			.then((data) => {
				console.log(data);
				fetchMediaList().then((data) => {
					setGrabState(elem, card, url in data);
				});
			});
	}

	function getvid(remotesource) {
		const term = document.getElementById("find").value;
		const mediaResults = document.getElementById("media-results");
		let url = `/${remotesource}/video/search/${term}`;

		fetch(url)
			.then((response) => response.json())
			.then((videodata) => {
				fetchMediaList().then((grabbedUrls) => {
					for (const vid of Object.keys(videodata)) {
						const { card, grab } = makeMediaCard(["px-1", "py-1"]);
						setGrabState(
							grab,
							card,
							videodata[vid]["big_url"] in grabbedUrls
						);
						grab.dataset.url = videodata[vid]["big_url"];
						grab.addEventListener("click", grabMedia);

						let vidhtml = document.createElement("video");
						let source = document.createElement("source");
						source.src = videodata[vid]["small_url"];
						vidhtml.appendChild(source);
						vidhtml.classList.add("flex-col");
						vidhtml.setAttribute("controls", "controls");
						vidhtml.setAttribute("preload", "none");
						vidhtml.setAttribute("poster", videodata[vid]["thumb"]);
						card.appendChild(vidhtml);
						card.appendChild(grab);
						mediaResults.insertAdjacentElement("afterbegin", card);
					}
				});
			});
	}

	function getPhotos(photoSource) {
		const term = document.getElementById("find").value;
		const mediaResults = document.getElementById("media-results");
		let url = `/${photoSource}/photo/search/${term}`;

		fetch(url)
			.then((response) => response.json())
			.then((data) => {
				fetchMediaList().then((grabbedUrls) => {
					for (const src of data) {
						const { card, grab } = makeMediaCard(["px-4", "py-4"]);
						setGrabState(grab, card, src in grabbedUrls);
						grab.dataset.url = src;
						grab.addEventListener("click", grabMedia);

						let imghtml = document.createElement("img");
						imghtml.src = src;
						imghtml.classList.add("flex-col");
						let imgfull = document.createElement("img");
						imgfull.src = src;
						imghtml.addEventListener("click", function () {
							fullImageDialog.appendChild(imgfull);
							fullImageDialog.showModal();
						});
						card.appendChild(imghtml);
						card.appendChild(grab);
						mediaResults.insertAdjacentElement("afterbegin", card);
					}
				});
			});
	}

	const sourceButtons = [
		[pexelsvideo, "video", "pexels"],
		[pixabayvideo, "video", "pixabay"],
		[pexels, "photo", "pexels"],
		[pixabay, "photo", "pixabay"],
		[unsplash, "photo", "unsplash"],
		[flickr, "photo", "flickr"]
	];
	for (const [button, kind, source] of sourceButtons) {
		button.addEventListener("click", () => {
			removeUnusedRemote();
			if (kind === "video") {
				getvid(source);
			} else {
				getPhotos(source);
			}
		});
	}
});
