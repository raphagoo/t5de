
function NotificationCenterTool(args) {
    this.imvu = args.imvu;
    this.eventBus = args.eventBus;
    this.$root = args.$root;
    this.rest = args.rest;
    this.window = args.window || window;

    this.eventBus.register('NotificationCenterTool.show', this.show.bind(this));
    // T5DE: a live-room invitation needs a real popup, which must be created on the main
    // thread - gecko callbacks are. Python stores the invite and fires this event.
    this.eventBus.register('t5de.liveInvitePending', function() {
        this.imvu.call('t5deTakeLiveInvite');
    }.bind(this));
    this.eventBus.register('NotificationCenterTool.hide', this.hide.bind(this));
    this.eventBus.register('NotificationCenterTool.toggle', this.toggle.bind(this));
    this.eventBus.register('NotificationCenterTool.reload', this.reload.bind(this));

    this.Promise = args.Promise;
    this.XMLHttpRequest = args.XMLHttpRequest;

    this.clickShow = false;

    this.eventBus.register('AdRegistry.update', function (eventName, info) {
        if ('toast' in info) {
            var url = info['toast'][0];
            var timeout = info['toast'][1];
            if (url) {
                this.addMarketingToast(url, timeout);
            }
        }
    }.bind(this));
    this.$root.find('.show-settings.link').bind('click', function() {
        this.imvu.call("triggerImvuUrl", "imvu:showMode?mode=settings");
        this.hide();
    }.bind(this));
    this.$root.find('.see-all.link').bind('click', function() {
        this.imvu.call("launchNamedUrl", "client_inbox");
        this.hide();
    }.bind(this));
    this.$root.find('.note').live('click', this.handleMarkAsRead.bind(this));
    this.$root.find('.mark-as-read').live('click', this.handleMarkAsRead.bind(this));
    this.$root.find('.menu .mark-all-read').live('click', function() {
        this.$root.find('.note.not-read').each(function(i,e) {
            this.imvu.call("markNotificationRead", $(e).attr('msg-id'));
            if ($(e).attr('data-responseText')) {
                var context = this.window.location.pathname + '*MarketingToast';
                this.imvu.call("sendUIEvent", context, 'markasread', {'responseText': $(e).attr('data-responseText')});
            }
        }.bind(this));
        this.reload();
    }.bind(this));
    this.$root.find('.ignore').live('click', function(e) {
        this.imvu.call('removeBuddy', $(e.target).parents('.note').attr('user-id'));
        this.imvu.call('deleteNotification', $(e.target).parents('.note').attr('msg-id'));
        this.reload();
    }.bind(this));
    this.imvu.call('setPref', 'NotificationCenterToolVisible', false);

    this.$root.find('.has_avatarcard').live('click', function(e) {
        this.imvu.call('showAvatarCard', $(e.target).parents('.note').attr('user-id'), {});
    }.bind(this));

    this.$root.find('.ft .close').live('click', function(e) {
        this.imvu.call('deleteNotification', $(e.target).parents('.note').attr('msg-id'));
        this.reload();
    }.bind(this));

    this.$root.find('.ft .play').live('click', function(e) {
        this.imvu.call('replyToWalkOffInvite', parseInt($(e.target).parents('.note').attr('walkoff-chatId'), 10), {'accept':true, 'inviter':  parseInt($(e.target).parents('.note').attr('walkoff-inviter'), 10)});
        this.imvu.call('deleteNotification', $(e.target).parents('.note').attr('msg-id'));
        this.reload();
    }.bind(this));

    this.$root.find('.hasResponseText').live('click', function(e) {
        var responseText = $(e.target).parents('.note').attr('data-responseText');
        if (responseText) {
            var context = this.window.location.pathname + '*MarketingToast';
            this.imvu.call("sendUIEvent", context, 'click', {'responseText': responseText});
        }
    }.bind(this));
}

NotificationCenterTool.prototype = {
    show: function() {
        this.eventBus.fire('friendTool.hide');
        this.imvu.call('setPref', 'NotificationCenterToolVisible', true)
        this.eventBus.fire('NotificationCenterTool.changeBackground', { state: 'normal' });
        this.clickShow = true;
        this.reload();
    },

    hide: function() {
        this.imvu.call('hide');
        this.imvu.call('setPref', 'NotificationCenterToolVisible', false);
    },

    toggle: function() {
        if (this.imvu.call('getPref', 'NotificationCenterToolVisible')) {
            this.hide();
        } else {
            this.show();
        }
    },

    reload: function() {
        var notifications = this.imvu.call('getAllNotifications');
        if (!this.imvu.call('getPref', 'NotificationCenterToolVisible')) {
            return;
        }
        if (!notifications || notifications.length == 0) {
            this.hide();
            return;
        }
        var $dataEl = this.$root.find('.items');
        $dataEl.empty();
        for (var i in notifications) {
            var note = notifications[i];
            var $msgEl = this.$root.find('#tmpl').clone().removeAttr('id').addClass('note not-read').toggle();
            $msgEl.attr('msg-id', note.id);
            $msgEl.find('.hd .title').text(note.title);
            if (note.isHtml) {
                $msgEl.addClass('rtp');
                $msgEl.find('.bd .comment').html(note.comment);
                IMVU.Client.util.turnLinksIntoLaunchUrls($msgEl, this.imvu);
            } else {
                $msgEl.find('.bd .comment').text(note.comment);
            }
            var userId = 0
            if (note.userId) {
                userId = note.userId;
            }
            $msgEl.attr('user-id', userId);
            if (note.match_uri) {
                $msgEl.attr('match-uri', note.match_uri);
            }
            if (note.questUrl) {
                $msgEl.attr('quest-url', note.questUrl);
            }
            var showFooter = false;
            if (note.ignoreBtn) {
                $msgEl.find('.ft .ignore').toggle();
                showFooter = true;
            }
            if (note.inviteBtn) {
                $msgEl.find('.ft .invite').toggle();
                if (note.userId && note.match_uri) {
                    $msgEl.find('.ft .invite').bind('click', function(e) {
                        this.imvu.call('inviteToChat', $(e.target).parents('.note').attr('user-id'));
                        this.rest.post($(e.target).parents('.note').attr('match-uri'), {status: 2});
                        this.imvu.call('deleteNotification', $(e.target).parents('.note').attr('msg-id'));
                        this.reload();
                    }.bind(this));
                }
                showFooter = true;
            }
            if (note.acceptBtn) {
                var buttonText = _T('Accept');
                $msgEl.find('.ft .accept').toggle();
                if (note.acceptBtnText) {
                    buttonText = note.acceptBtnText;
                }
                $msgEl.find('.ft .accept').text(buttonText);
                if (note.userId && note.match_uri) {
                    $msgEl.find('.ft .accept').bind('click', function(e) {
                        this.imvu.call('addBuddy', parseInt($(e.target).parents('.note').attr('user-id'), 10), 'client notification');
                        this.rest.post($(e.target).parents('.note').attr('match-uri'), {status: 3});
                        this.imvu.call('deleteNotification', $(e.target).parents('.note').attr('msg-id'));
                        this.reload();
                    }.bind(this));
                } else {
                    $msgEl.find('.ft .accept').bind('click', function(e) {
                        this.imvu.call('addBuddy', parseInt($(e.target).parents('.note').attr('user-id'), 10), 'client toaster');
                        this.imvu.call('deleteNotification', $(e.target).parents('.note').attr('msg-id'));
                        this.reload();
                    }.bind(this));
                }
                showFooter = true;
            }
            if (note.closeBtn) {
                $msgEl.find('.ft .close').toggle();
                showFooter = true;
            }
            if (note.showBtn) {
                var $showButton = $msgEl.find('.ft .show');
                $showButton.toggle();
                if (note.questUrl) {
                    $showButton.bind('click', function(e) {
                        this.eventBus.fire('QuestsTool.ShowDialog', {url: $(e.target).parents('.note').attr('quest-url'), done: true});
                    }.bind(this));
                } else {
                    $showButton.bind('click', function() {
                        this.imvu.call("launchNamedUrl", "client_inbox");
                        this.hide();
                    }.bind(this));
                }
               showFooter = true;
            }
            if (note.showUiEventName) {
                $showButton.attr('data-ui-name', note.showUiEventName);
            }
            if (note.playBtn) {
                if (note.chatId) {
                    $msgEl.attr('walkoff-chatId', note.chatId);
                }
                if (note.inviter) {
                    $msgEl.attr('walkoff-inviter', note.inviter);
                }
                $msgEl.find('.ft .play').toggle();
                showFooter = true;
            }
            // T5DE: live-room invitation (raised by ChatGateway.watch_invites from the
            // user's activity feed). Joining goes through the normal room url handler, so
            // the live-room join path in ChatGateway does the rest.
            if (note.joinBtn) {
                if (note.liveRoomId) {
                    $msgEl.attr('live-room', note.liveRoomId);
                }
                $msgEl.find('.ft .join').toggle();
                $msgEl.find('.ft .join').bind('click', function(e) {
                    var $note = $(e.target).parents('.note'),
                        roomId = $note.attr('live-room');
                    if (roomId) {
                        this.imvu.call('triggerImvuUrl', 'imvu:room/' + roomId);
                    }
                    this.imvu.call('deleteNotification', $note.attr('msg-id'));
                    this.reload();
                }.bind(this));
                showFooter = true;
            }
            if (note.responseText) {
                var context = this.window.location.pathname + '*MarketingToast';
                if (this.clickShow) {
                    //  this should be fired in response to the NC opening
                    this.imvu.call("sendUIEvent", context, 'click', {'responseText': note.responseText});
                }
                $msgEl.attr('data-responseText', note.responseText);
                $msgEl.addClass('hasResponseText');
            }
            if (note.read) {
                $msgEl.removeClass('not-read');
            }
            if (note.avpic_url && note.avpic_url != 'about:blank') {
                var background = 'url(' + note.avpic_url+ ')';
                $msgEl.find('.friend_pic').addClass('has_avatarcard');
                $msgEl.find('.friend_pic').css('background-image', background);
            } else {
                $msgEl.find('.friend_pic').removeClass('friend_pic');
            }

            $msgEl.find('.ft').toggle(showFooter);
            $msgEl.appendTo($dataEl);
        }
        if (notifications.length > 0) {
            var menusHeight = 44,
                dataHeight = 105*notifications.length,
                scrollbarWidth = 12,
                dataWidth = 255;
            this.imvu.call('show');
            this.$root.find('.data .items').css('height', dataHeight);

        } else {
            this.imvu.call('hide');
        }
        this.clickShow = false;
    },

    handleMarkAsRead: function(e) {
        if ($(e.target).parents().hasClass('not-read')) {
            this.imvu.call("markNotificationRead", $(e.target).parents('.note.not-read').attr('msg-id'), true);
            this.reload();
        }
    },

    setHeight: function(height) {
        this.$root.find('.data .items').css('height', height);
    },

    addMarketingToast: function (url, timeout) {
        http(this.imvu, this.Promise, this.XMLHttpRequest, url).then(
            function (xhr) {
                try {
                    var table = this.imvu.call('getLocalStoreValue', 'nc_toast_cache', []);
                    var responseText = xhr.responseText;

                    var key = computeHash(responseText);
                    var expiration = AssocList.lookup(table, key, 0);
                    var timeoutSeconds = timeout * 1000;
                    var now = Date.now();

                    if (now > expiration) {
                        table.push([key, now + timeoutSeconds]);
                        AssocList.removeIf(table, function(e) { return e[1] < now; });
                        AssocList.trim(table, 100);

                        this.imvu.call('setLocalStoreValue', 'nc_toast_cache', table);

                        var response = JSON.parse(responseText);
                        var text = response.text;
                        if (response.url && response.url.length) {
                            var anchor = document.createElement('a');
                            anchor.href = response.url;
                            anchor.innerHTML = text;

                            var outer = document.createElement('span');
                            outer.appendChild(anchor);
                            text = outer.innerHTML;
                        }

                        notificationRecord = {
                            'title': '' + response.headline,
                            'comment': '' + text,
                            'notificationType' : 7,
                            'avpic_url': 'about:blank',
                            'isHtml': true,
                            'responseText': responseText,
                            'timeout': timeout
                        };
                        if (response.dont_pop) {
                            notificationRecord['dont_pop'] = true;
                        } else {
                            var context = this.window.location.pathname + '*MarketingToast';
                            this.imvu.call("sendUIEvent", context, 'pop', {'responseText': responseText});
                        }
                        this.imvu.call('addNotification', notificationRecord);
                    } else {
                        console.log("Discarding toast because the customer has seen it before");
                    }

                } catch (e) {
                    console.log("Exception when creating toast", e);
                    throw e;
                }
            }.bind(this),
            function (xhr) {
                console.log("Getting marketo toast failed:", err.responseText);
            }
        );
    },
}
