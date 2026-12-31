// Lets the portal connect DS players. Loaded into melonDS with LD_PRELOAD by autostart.sh.
//
// melonDS can only start or join a LAN game from its own windows. This presses the same
// buttons a player would, and hides the window that stays open. It uses nothing but Qt and
// the names in melonDS's interface. If those ever change, it reports "failed" and the
// player can still use the menu.
//
// Files in $EMU_PORTAL_CTL:
//   lan         written by the portal, one line: "off ID", "host ID" or "join ID HOST".
//               A new ID makes a repeated instruction a new one.
//   lan-status  written here: that same line, then a line with the state and the number of
//               players: "off 0", "host 2", "joined 2", "lost 0" or "failed 0".

#include <QAbstractItemModel>
#include <QAbstractItemView>
#include <QAction>
#include <QApplication>
#include <QDialog>
#include <QEventLoop>
#include <QFile>
#include <QInputDialog>
#include <QMessageBox>
#include <QPushButton>
#include <QSaveFile>
#include <QTimer>

#include <arpa/inet.h>
#include <netdb.h>

namespace {

QString dir, done, address, reported;
bool working = false;
bool failed = false;

QByteArray read(const QString &name) {
    QFile file(dir + "/" + name);
    return file.open(QIODevice::ReadOnly) ? file.readAll().trimmed() : QByteArray();
}

void report(const QString &state) {
    const QString text = done + "\n" + state + "\n";
    if (text == reported) return;
    QSaveFile file(dir + "/lan-status");
    if (file.open(QIODevice::WriteOnly) && file.write(text.toUtf8()) >= 0 && file.commit()) reported = text;
}

QDialog *dialog(const char *type) {
    for (QWidget *widget : QApplication::topLevelWidgets())
        if (widget->inherits(type) && !widget->property("left").toBool()) return qobject_cast<QDialog *>(widget);
    return nullptr;
}

bool choose(const QString &text) {
    for (QWidget *window : QApplication::topLevelWidgets())
        for (QAction *action : window->findChildren<QAction *>())
            if (action->text().remove('&') == text && action->isEnabled()) {
                action->trigger();
                return true;
            }
    return false;
}

QString resolve(const QString &host) {
    addrinfo hints{}, *found = nullptr;
    hints.ai_family = AF_INET;
    if (getaddrinfo(host.toUtf8().constData(), nullptr, &hints, &found) != 0 || !found) return {};
    char text[INET_ADDRSTRLEN] = "";
    inet_ntop(AF_INET, &reinterpret_cast<sockaddr_in *>(found->ai_addr)->sin_addr, text, sizeof text);
    freeaddrinfo(found);
    return text;
}

// Answers the questions melonDS asks while an instruction is carried out.
void answer() {
    if (!working) return;
    QWidget *asked = QApplication::activeModalWidget();
    if (auto *input = qobject_cast<QInputDialog *>(asked)) {
        input->setTextValue(address);
        input->accept();
    } else if (auto *box = qobject_cast<QMessageBox *>(asked)) {
        if (box->text().startsWith("Failed to")) failed = true;
        if (auto *yes = box->button(QMessageBox::Yes)) yes->click();
        else box->accept();
    }
}

// A window that opens and closes within one instant freezes the picture, so each one gets
// the time to appear.
void settle() {
    QEventLoop loop;
    QTimer::singleShot(200, &loop, &QEventLoop::quit);
    loop.exec();
}

// The windows above take the keyboard with them.
void focus() {
    for (QWidget *window : QApplication::topLevelWidgets())
        if (window->inherits("MainWindow") && window->isVisible() && !QApplication::activeModalWidget()) {
            window->raise();
            window->activateWindow();
            return;
        }
}

void leave() {
    if (auto *game = dialog("LANDialog")) {
        game->accept();
        game->setProperty("left", true);  // Qt deletes it a little later
        settle();
    }
}

void host() {
    if (!choose("Host LAN game")) return;
    settle();
    if (auto *start = dialog("LANStartHostDialog")) {
        start->accept();
        if (failed) start->reject();
    }
}

void join() {
    if (!choose("Join LAN game")) return;
    settle();
    auto *start = dialog("LANStartClientDialog");
    if (!start) return;
    for (QPushButton *button : start->findChildren<QPushButton *>())
        if (button->text().startsWith("Direct connect")) {
            button->click();  // returns once it is connected, or has given up
            break;
        }
    if (!dialog("LANDialog"))
        if (auto *still = dialog("LANStartClientDialog")) still->reject();
}

QString state(const QString &kind) {
    auto *game = dialog("LANDialog");
    if (!game) return failed || kind != "off" ? "failed 0" : "off 0";
    int players = 0;
    bool lost = false;
    if (auto *list = game->findChild<QAbstractItemView *>("tvPlayerList"))
        for (int row = 0; row < list->model()->rowCount(); row++) {
            const QString status = list->model()->index(row, 2).data().toString();
            if (status == "Connected" || status == "Game host") players++;
            if (status == "Connection lost") lost = true;
        }
    if (kind == "join" && lost && players < 2) return "lost 0";
    return QString("%1 %2").arg(kind == "join" ? "joined" : "host").arg(players);
}

void tick() {
    if (working) return;
    const QString wanted = QString::fromUtf8(read("lan"));
    if (wanted.isEmpty()) return;
    const QStringList words = wanted.split(' ');
    if (wanted != done) {
        // A player who is using these windows, or any other dialog, is not interrupted.
        if (QApplication::activeModalWidget()) return;
        working = true;
        failed = false;
        leave();
        if (words[0] == "host") host();
        if (words[0] == "join" && words.size() > 2) {
            address = resolve(words[2]);
            if (address.isEmpty()) failed = true;
            else join();
        }
        settle();
        if (auto *game = dialog("LANDialog")) game->hide();
        settle();
        focus();
        done = wanted;
        working = false;
    }
    report(state(words[0]));
}

void start() {
    dir = qEnvironmentVariable("EMU_PORTAL_CTL", "/config/.emu-portal");
    QTimer::singleShot(0, qApp, [] {
        auto *answers = new QTimer(qApp);
        QObject::connect(answers, &QTimer::timeout, answer);
        answers->start(50);
        auto *ticks = new QTimer(qApp);
        QObject::connect(ticks, &QTimer::timeout, tick);
        ticks->start(500);
    });
}

}  // namespace

Q_COREAPP_STARTUP_FUNCTION(start)
