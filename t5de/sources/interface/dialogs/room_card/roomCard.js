// T5DE: comma separated own-property names, for the avatar-info log line.
function t5deKeys(obj) {
    var out = [];
    for (var k in obj) {
        if (Object.prototype.hasOwnProperty.call(obj, k)) {
            out.push(k);
        }
    }
    return out.join(',');
}

var RoomCard = function(roomInfo, imvu, net) {
    this.roomInfo = roomInfo;
    this.isFavorite = false;
    this.imvu = imvu;
    this.net = net;

    this.showAvatarCardForRoomOwner = function() {
        this.showAvatarCard(this.ownerCid, {avname:this.ownerName});
    };

    if (!roomInfo) {
        return;
    }

    this.util = new RoomUtil({network: this.net, imvu: this.imvu});

    this.hideGoButton = roomInfo.hideGoButton;
    this.ownerCid = roomInfo.owner_cid;
    this.ownerName = roomInfo.owner || '';
    this.roomInstanceId = roomInfo.roomInstanceId || roomInfo.room_instance_id;

    // T5DE: live (audience) rooms have no chat server-side, so the legacy
    // room_info.php service reports them as empty. Python fetches the real
    // scene roster and injects it into dialogInfo as
    //   [{userId: <int|str>, name: <str>, seat: <str|null>, presenter: <bool>}, ...]
    // together with an explicit t5deLive flag (an ordinary room must keep its legacy
    // participant list, which is why the presence of the roster alone is not used).
    // (see _t5de_kit/patches/imvu/gateway/ChatGateway.py, fetch_room_occupants).
    if (typeof roomInfo.t5deLive !== 'undefined') {
        this.t5deIsLive = !!roomInfo.t5deLive;
    } else {
        this.t5deIsLive = (typeof roomInfo.t5deOccupants !== 'undefined' && roomInfo.t5deOccupants !== null);
    }
    this.t5deOccupants = this.t5deIsLive ? (roomInfo.t5deOccupants || []) : null;
    this.t5deAvatarInfosRequested = false;
    this.t5deAvatarInfosResolved = 0;
    this.t5deLastResults = null;
    if (this.t5deIsLive && typeof this.t5deOccupants.length === 'undefined') {
        // not the array we expect - leave the card on its normal code path
        this.t5deIsLive = false;
        this.t5deOccupants = null;
    }

    this.roomName = roomInfo.name || '';
    this.description = roomInfo.description || '';
    this.imageUrl = roomInfo.imageUrl || roomInfo.image_url || '';
    this.enableFlagging = roomInfo.enableFlagging;
    if (typeof this.ownerCid == 'undefined') {
        this.ownerCid = roomInfo.customers_id;
    }
    if (typeof this.enableFlagging == 'undefined') {
        this.enableFlagging = roomInfo.enable_flagging;
    }
    if (!this.ownerName && roomInfo.customers_name) {
        this.ownerName = roomInfo.customers_name;
    }
    if (!this.ownerName && roomInfo.customers_avatar_name) {
        this.ownerName = roomInfo.customers_avatar_name;
    }
    if (typeof this.ownerCid == 'undefined' && this.roomInstanceId) {
        var roomInstanceParts = this.roomInstanceId.split('-');
        if (roomInstanceParts.length > 0) {
            this.ownerCid = parseInt(roomInstanceParts[0], 10);
        }
    }
    $('#close_button').click(this.endRoomCard.bind(this, false));
    onEscKeypress(this.endRoomCard.bind(this, false));

    this.bindOrHideFlagLink();
    $('#favorite-button').bind('click', this.onFavoriteButtonClicked.bind(this));
    $('#owner-name').bind('click', this.showAvatarCardForRoomOwner.bind(this));

    $('#go').bind('click', this.endRoomCard.bind(this, true));
    $('#roomfull').bind('click', this.endRoomCard.bind(this, false));
    $('#roomfull').hide();

    $('#vip-logo').bind('click', function () { this.imvu.call('showVipInfo'); }.bind(this));
    $('#ap-logo').bind('click', function () { this.imvu.call('showApInfo'); }.bind(this));
    $('#applus-logo').bind('click', function () { this.imvu.call('showApPlusInfo'); }.bind(this));
    $('#room-title').text(this.roomName);
    $('#owner-name').text(this.ownerName);
    $('#description-body').text((this.description !== '') ? this.description : _T("No description available."));
    if (this.imageUrl){
        $('#room-image').append($('<img/>').attr('src', this.imageUrl));
    } else {
        $('#room-image').append($('<img/>').attr('src', "http://userimages.imvu.com/imvufiles/rooms/image/default_245.png"));
    }
    $('#language-name').text(roomInfo.language);

    this.configureOccupancy(roomInfo);
    if (this.t5deIsLive) {
        // The roster is already in hand; show it straight away instead of the
        // spinner, then let room_info.php refresh the visitor/boot counters.
        this.renderT5deOccupants(null);
    }
    if (roomInfo.isAP){
        $('#ap-logo').show();
    } else {
        $('#ap-logo').hide();
    }
    if (roomInfo.isAPPlus) {
        $('#applus-logo').show();
        $('#ap-logo').hide();
    } else {
        $('#applus-logo').hide();
    }
    if (roomInfo.isVIP){
        $('#vip-logo').show();
    } else {
        $('#vip-logo').hide();
    }
    if (roomInfo.isAV){
        $('#av-logo').show();
    } else {
        $('#av-logo').hide();
    }

    if (roomInfo.showFavorite == false) {
        $('#favorite-button').hide();
    } else {
        $('#favorite-button').show();
    }
    this.isFavorite = roomInfo.isFavorite;
    this.configureFavorite();
    if (roomInfo.hideGoButton) {
        $('#go').hide();
        $('#roomFull').hide();
    }

    if (typeof(roomInfo.rating) != 'undefined' && parseInt(roomInfo.rating)) {
        this.ratingHeartsWidget = new IMVU.Client.widget.Hearts({
            'root': '#rating-label #rating-icons',
            'fill': roomInfo.rating,
            'max': 5,
            'type': 'SmallStar'
        });
        $('#rating-label').show();
    } else {
        $('#rating-label').hide();
    }

    serviceRequest({
        method: 'GET',
        uri: '/api/rooms/room_info.php?room_id=' + this.roomInstanceId,
        network: this.net,
        imvu: this.imvu,
        json: true,
        callback: this.updateOccupancy.bind(this)
    })
};

RoomCard.prototype = {
    configureFavorite : function(){
        if (this.isFavorite){
            $('#favorite-button').addClass('is-favorite');
            $('#favorite-button').text(_T("Remove from favorites"));
        } else {
            $('#favorite-button').removeClass('is-favorite');
            $('#favorite-button').text(_T("Add to favorites"));
        }
    },

    showAvatarCard: function(cid, starting_info) {
        var extra_args = {suppressChatButtons: true};
        this.imvu.call('showAvatarCard', cid, starting_info, extra_args);
    },

    bindOrHideFlagLink: function() {
        if (this.enableFlagging !== false && this.ownerCid != this.imvu.call('getCustomerId')) {
            $('#safety-button').bind('click', this.showSafetyDialog.bind(this));
        } else {
            $('#safety-button').hide();
        }
    },

    configureOccupancy: function(roomInfo) {
        // Live rooms are opened through paths that do not carry maxOccupancy;
        // fall back to the room_list / room_info spelling and remember it.
        var maxOccupancy = parseInt(roomInfo.maxOccupancy, 10);
        if (isNaN(maxOccupancy)) {
            maxOccupancy = parseInt(roomInfo.max_users, 10);
        }
        if (isNaN(maxOccupancy)) {
            maxOccupancy = 0;
        }
        this.maxOccupancy = maxOccupancy;

        var occupantList = $('#occupants-list');
        for(var i = 0; i < maxOccupancy; i++) {
            var item = $('<div class="occupant"></div>');
            item.text('');
            occupantList.append(item);
        }
        this.updateFullness(this.t5deIsLive ? this.t5dePresenterCount() : 0, maxOccupancy);
    },

    // T5DE: only presenters occupy the room's capacity; viewers are listed separately.
    t5dePresenterCount: function() {
        var list = this.t5deOccupants || [], count = 0;
        for (var i = 0; i < list.length; i++) {
            if (!list[i] || list[i].presenter !== false) {
                count++;
            }
        }
        return count;
    },

    t5deViewerCount: function() {
        var list = this.t5deOccupants || [], count = 0;
        for (var i = 0; i < list.length; i++) {
            if (list[i] && list[i].presenter === false) {
                count++;
            }
        }
        return count;
    },

    updateFullness: function(participants, max) {
        participants = parseInt(participants, 10);
        max = parseInt(max, 10);
        if (isNaN(participants)) { participants = 0; }
        if (isNaN(max)) { max = 0; }
        // max == 0 means "capacity unknown": show the count on its own rather
        // than reporting an empty room as full (0 / 0).
        $('#fullness-label').text(max > 0 ? (participants + ' / ' + max) : String(participants));
        if(max > 0 && participants >= max && !this.hideGoButton) {
            $('#go').hide();
            $('#roomfull').show();
        } else if (!this.hideGoButton) {
            $('#go').show();
            $('#roomfull').hide();
        }
    },

    // T5DE: draw the live-room scene roster (country flag + username + seat) into
    // the existing occupants list so the card's own CSS, scroll box and fullness
    // label apply. The REST roster only carries ids, so usernames/countries are
    // filled in asynchronously by t5deRequestAvatarInfos().
    renderT5deOccupants: function(results) {
        if (typeof results !== 'undefined') {
            this.t5deLastResults = results;
        }
        results = this.t5deLastResults;

        var occupantList = $('#occupants-list');
        occupantList.find('.occupant-list-spinner').hide();
        occupantList.children('.occupant').remove();

        // a live roster has no gender/age/download size: show seat instead
        $('#occupants-column-gender, #occupants-column-age, #occupants-column-speed').hide();
        $('#occupants-column-seat').show();

        var occupants = (this.t5deOccupants || []).slice(0);
        occupants.sort(function(a, b) {
            var sa = parseInt(a && a.seat, 10), sb = parseInt(b && b.seat, 10);
            if (isNaN(sa)) { sa = 1e6; }
            if (isNaN(sb)) { sb = 1e6; }
            if (sa !== sb) { return sa - sb; }
            var na = String((a && a.name) || '').toUpperCase(),
                nb = String((b && b.name) || '').toUpperCase();
            if (na === nb) { return 0; }
            return (na < nb) ? -1 : 1;
        });

        for (var i = 0; i < occupants.length; i++) {
            var occupant = occupants[i] || {},
                cid = parseInt(occupant.userId, 10),
                item = $('<div class="occupant t5de-live-occupant"></div>');

            var countryFlag = this.t5deCountryCode(occupant),
                countryText = this.t5deCountryText(occupant);
            if (countryFlag !== null) {
                var flag = $('<img class="flag"/>');
                flag.attr('src', '../../img/flags/' + countryFlag + '.gif');
                if (countryText) {
                    flag.attr('title', countryText);
                }
                item.append(flag);
            } else if (countryText) {
                item.append($('<span class="country"></span>').text(countryText).attr('title', countryText));
            }

            var name = $('<span class="name"></span>');
            name.text(this.t5deDisplayName(occupant));
            if (!isNaN(cid)) {
                name.attr('title', (occupant.name || cid) + (occupant.seat ? ' (' + _T('seat') + ' ' + occupant.seat + ')' : ''));
                name.bind('click', function(c, n) {
                    this.showAvatarCard(c, {avname: n});
                }.bind(this, cid, occupant.name));
            }
            item.append(name);

            var seat = $('<span class="seat"></span>');
            if (occupant.presenter === false) {
                seat.text(_T('viewer'));
            } else if (occupant.seat !== null && typeof occupant.seat !== 'undefined' && occupant.seat !== '') {
                seat.text(_T('seat') + ' ' + occupant.seat);
            } else {
                seat.text(_T('presenter'));
            }
            item.append(seat);

            occupantList.append(item);
        }

        var max = this.maxOccupancy;
        if (results && results.max_users) {
            var fromRoomInfo = parseInt(results.max_users, 10);
            if (!isNaN(fromRoomInfo) && fromRoomInfo > 0) {
                max = fromRoomInfo;
                this.maxOccupancy = max;
            }
        }
        var presenterCount = this.t5dePresenterCount();
        var viewerCount = this.t5deViewerCount();
        this.roomInfo.num_participants = presenterCount;
        this.updateFullness(presenterCount, max);

        if (results) {
            // for a live room the legacy visitors_count is not meaningful: show our own
            // viewer count (audience members who are not on stage) instead
            if (typeof viewerCount === 'number') {
                $('#visitors-count').text(viewerCount);
            } else {
                $('#visitors-count').text((results.visitors_count && results.visitors_count >= 0) ? results.visitors_count : "N/A");
            }
            $('#boot-count').text((results.boot_count && results.boot_count >= 0) ? results.boot_count : "N/A");
        } else if (typeof viewerCount === 'number') {
            $('#visitors-count').text(viewerCount);
        }

        this.t5deRequestAvatarInfos();


        // evidence for IMVULog.log (the card itself is not inspectable from Python)
        if (typeof IMVU !== 'undefined' && IMVU.log) {
            IMVU.log('t5de: room card drew ' + presenterCount + ' presenters and ' + viewerCount +
                     ' viewers (fullness ' + presenterCount + '/' + max + ') for ' + (this.roomInstanceId || '?'));
        }
    },

    // ---- T5DE live-room roster helpers -------------------------------------
    // The REST roster (dialogInfo.t5deOccupants) only carries ids for live rooms,
    // so the username and the country come from the client's own avatar info
    // manager (UserGeckoListener.getAvatarInfos -> avatarName / country_code).
    t5deDisplayName: function(occupant) {
        var name = occupant && occupant.name;
        if (name && String(name) !== String(occupant.userId)) {
            return String(name);
        }
        return '\u2026'; // resolved asynchronously
    },

    t5deCountryCode: function(occupant) {
        var code = occupant && (occupant.country_code || occupant.country || occupant.country_id);
        if (code === null || typeof code === 'undefined' || code === '') {
            return null;
        }
        return /^\d+$/.test(String(code)) ? String(code) : null;
    },

    t5deCountryText: function(occupant) {
        if (!occupant) {
            return null;
        }
        var text = occupant.location || occupant.country_name;
        if (!text) {
            // a 2-letter country code has no flag gif in this client: show it as text
            var code = occupant.country;
            if (code && !/^\d+$/.test(String(code))) {
                text = String(code);
            }
        }
        if (!text) {
            return null;
        }
        return String(text);
    },

    t5deRequestAvatarInfos: function() {
        if (this.t5deAvatarInfosRequested || typeof IMVU === 'undefined' || !IMVU.callAsync) {
            return;
        }
        var ids = [], i, cid;
        for (i = 0; i < (this.t5deOccupants || []).length; i++) {
            cid = parseInt(this.t5deOccupants[i] && this.t5deOccupants[i].userId, 10);
            if (!isNaN(cid) && cid > 0 && ids.indexOf(cid) === -1) {
                ids.push(cid);
            }
        }
        if (!ids.length) {
            return;
        }
        this.t5deAvatarInfosRequested = true;
        var self = this;
        // plain closure, not .bind(): IMVU.callAsync logs callback.toSource()
        IMVU.callAsync('getAvatarInfos', function(infos) {
            self.t5deApplyAvatarInfos(infos);
        }, this.imvu, ids);
    },

    t5deApplyAvatarInfos: function(infos) {
        var byCid = {}, i, resolved = 0, sample = null;
        for (i = 0; infos && i < infos.length; i++) {
            var info = infos[i];
            if (!info) {
                continue;
            }
            var cid = parseInt(info.userId, 10);
            if (isNaN(cid)) {
                continue;
            }
            byCid[cid] = info;
            resolved++;
            if (sample === null) {
                sample = info;
            }
        }

        for (i = 0; i < (this.t5deOccupants || []).length; i++) {
            var occupant = this.t5deOccupants[i] || {},
                known = byCid[parseInt(occupant.userId, 10)];
            if (!known) {
                continue;
            }
            if (known.avatarName) {
                occupant.name = known.avatarName;
            }
            if (known.country_code !== null && typeof known.country_code !== 'undefined') {
                occupant.country_code = known.country_code;
            }
            if (known.location) {
                occupant.location = known.location;
            }
        }

        if (typeof IMVU !== 'undefined' && IMVU.log) {
            IMVU.log('t5de: avatar infos resolved ' + resolved + '/' + (this.t5deOccupants || []).length +
                     ' for ' + (this.roomInstanceId || '?') +
                     (sample ? (' keys=' + t5deKeys(sample) + ' name=' + sample.avatarName +
                                ' country_code=' + sample.country_code + ' location=' + sample.location) : ' (none)'));
        }
        this.t5deAvatarInfosResolved = resolved;
        this.renderT5deOccupants();
    },

    updateOccupancy: function(results, error) {
        $('#occupants-list .occupant-list-spinner').hide();
        if (this.t5deIsLive) {
            // room_info.php answers for live rooms but always with an empty
            // participant list; the scene roster rendered by
            // renderT5deOccupants() is the authoritative one. Use the response
            // only for the counters it does provide.
            if (!error && results) {
                this.renderT5deOccupants(results);
            }
            return;
        }
        if (error) {
            IMVU.Client.widget.showAlert(_T('IMVU Error'), _T('There was an error retrieving information for the room card.  Please try again later.'), this.imvu);
        } else {
            var occupantList = $('#occupants-list');
            var occupantItems = occupantList.children('.occupant');
            var foundFriends = false;
            var index = 0;

            $('#visitors-count').text((results.visitors_count && results.visitors_count >= 0) ? results.visitors_count : "N/A");
            $('#boot-count').text((results.boot_count && results.boot_count >= 0) ? results.boot_count : "N/A");

            results.participants = _.sortBy(results.participants, function(participant) {
                return participant.avatar_name.toUpperCase();
            });
            for (var i in results.participants) {
                var participant = results.participants[index],
                    cid = parseInt(participant.customers_id, 10);
                var item;

                if (index < occupantItems.length) {
                    item = $(occupantItems[index]);
                } else {
                    item = $('<div class="occupant"></div>');
                    item.text('');
                    occupantList.append(item);
                }

                if (participant.is_friend) {
                    item.append($('<img class="friendIcon" src="../../chat_rooms/img/icon_friend_online.png"/>'));
                    item.addClass('friend');
                    foundFriends = true;
                }

                item.append($('<img class="flag"/>').attr('src', '../../img/flags/'+ participant.country +'.gif'));

                var name = $('<span class="name"/></name>');
                name.text(participant.avatar_name);
                name.bind('click', function (c, p) {
                    this.showAvatarCard(c, {
                        avname: p.avatar_name,
                        country_code: p.country
                    });
                }.bind(this, cid, participant));
                item.append(name);

                var gender = $('<span class="gender"></span>');
                gender.text(participant.gender ? (participant.gender == 'm' ? _T("male") : _T("female")): _T("hidden"));
                item.append(gender);

                var age = $('<span class="age"></span>');
                age.text(participant.age);
                item.append(age);

                var size = $('<span class="speed"></span>');
                size.text(IMVU.Client.util.number_format(parseInt(participant.avatar_download_size * 0.001, 10)) + ' kb');
                item.append(size);

                var friendStatus = $('<span class="add-friend"></span>');
                friendStatus.text(participant.is_friend ? _T("already friended") : _T("add as friend"));
                if (!participant.is_friend && (cid != this.imvu.call('getCustomerId')) && (this.imvu.call('getBuddyType', cid) != "INVITE_SENT")) {
                    friendStatus.addClass('not_friended');
                    friendStatus.bind('click', function (fs, c) {
                        this.imvu.call('addBuddy', c, 'client roomcard');
                        fs.removeClass('not_friended');
                        this.imvu.call('recordFact', 'Friend Added (client, r:roomcard)', {'owner_cid': this.imvu.call('getCustomerId')});
                    }.bind(this, friendStatus, cid));
                }
                item.append(friendStatus);

                index++;
            }
            if (foundFriends){
                $('#occupants-friend-notice').addClass('found-friend');
            }
            $('.add-friend').each(function() {
                $(this).width(parseInt($(this)[0].clientWidth));
                $(this).width(parseInt($(this).width()) + 24);
            });
            this.roomInfo.num_participants = index;
            this.updateFullness(index, results.max_users);
        }
    },

    showSafetyDialog: function() {
        var configVar = this.imvu.call('getImvuConfigVariable', 'client.roomcard_flagging');
        var titleText = _T('Flag ') + '"' + this.roomName + '"';
        var messageText = _T('Please tell us what you find inappropriate about this chat room. For your reference, you can find our Terms of Service') +
            '<a id="tos" href="http://www.imvu.com/catalog/web_info.php?section=Info&topic=terms_of_service"> ' + _T('here') + ':</a>';
        var legacyMessageText = _T('This room photo will be submitted to IMVU customer service for review.');
        if (configVar == '1') {
            dialogInfo = {
                'uri':'chrome://imvu/content/dialogs/flag_content/index_flag_dialog.html',
                'service_url': '/api/flag_content/flag_publicroom.php',
                'title': titleText,
                'post_data': {
                    'room_instance_id': this.roomInstanceId,
                    'flag_type':''
                },
                'get_reasons_from_server': {
                    'content_type': 'publicroom',
                    'content_id': this.roomInstanceId
                },
                'message': messageText
            };
            this.imvu.call('showModalFlaggingDialog', dialogInfo);
        } else {
            dialogInfo = {
                'uri':'chrome://imvu/content/dialogs/flag_content/index_flag_dialog.html',
                'service_url': '/api/flag_content/flag_publicroom.php',
                'title': titleText,
                'post_data': {
                    'room_instance_id': this.roomInstanceId,
                    'flag_type': 'photo'
                },
                'message': legacyMessageText
            };
            this.imvu.call('showModalFlaggingDialog', dialogInfo);
        }
    },

    onFavoriteButtonClicked: function(e, args){
        var self = this;

        function toggleIcon() {
            self.isFavorite = !self.isFavorite;
            self.configureFavorite();
        }

        var self = this;
        function onComplete(response) {
            if (!response.ok) {
                toggleIcon(); // undo
                var titelAndMessage = this.util.getFriendlyErrorDialogMessage(response.reason);
                this.imvu.call('showErrorDialog', titelAndMessage.title, titelAndMessage.message);
            }
            if(this.isFavorite) {
                IMVU.Client.EventBus.fire('AddFavorite',{'roomId':this.roomInstanceId});
            } else {
                IMVU.Client.EventBus.fire('RemoveFavorite',{'roomId':this.roomInstanceId});
            }
        }

        toggleIcon(); // optimistic
        this.util[this.isFavorite ? 'addFavorite' : 'removeFavorite'](this.roomInstanceId, onComplete.bind(this), this.net, this.imvu.call);
    },

    endRoomCard : function(shouldJoin) {
        this.imvu.call('endDialog', {'shouldJoin':shouldJoin, 'isFavorite':this.isFavorite});
    }
};
