package dev.namecard.app.cards.ui

import android.content.ActivityNotFoundException
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.provider.ContactsContract
import android.provider.ContactsContract.CommonDataKinds
import dev.namecard.app.cards.domain.ContactDraft
import dev.namecard.app.cards.domain.PhoneKind

// 화면 계층: 폰의 연락처 앱에 "새 연락처 추가" 화면을 명함 값으로 채워 연다.
// 앱이 직접 연락처를 쓰지 않으므로 연락처 권한이 필요 없다. 저장은 사용자가 연락처 앱에서 누른다.

/** 연락처 추가 화면을 연다. 연락처 앱이 없으면 false. */
fun openContactInsert(context: Context, draft: ContactDraft): Boolean {
    val intent = Intent(ContactsContract.Intents.Insert.ACTION).apply {
        type = ContactsContract.RawContacts.CONTENT_TYPE
        if (draft.name.isNotEmpty()) putExtra(ContactsContract.Intents.Insert.NAME, draft.name)
        if (draft.company.isNotEmpty()) putExtra(ContactsContract.Intents.Insert.COMPANY, draft.company)
        if (draft.jobTitle.isNotEmpty()) putExtra(ContactsContract.Intents.Insert.JOB_TITLE, draft.jobTitle)
        if (draft.address.isNotEmpty()) putExtra(ContactsContract.Intents.Insert.POSTAL, draft.address)
        // 전화번호는 여러 개라 한 줄씩 넣는다(이름 붙은 칸은 세 개까지만 있다). 이메일, 홈페이지도 같은 방식이다
        val rows = ArrayList<ContentValues>()
        draft.phones.forEach { phone ->
            rows += ContentValues().apply {
                put(ContactsContract.Data.MIMETYPE, CommonDataKinds.Phone.CONTENT_ITEM_TYPE)
                put(CommonDataKinds.Phone.NUMBER, phone.number)
                put(
                    CommonDataKinds.Phone.TYPE,
                    if (phone.kind == PhoneKind.MOBILE) CommonDataKinds.Phone.TYPE_MOBILE else CommonDataKinds.Phone.TYPE_WORK,
                )
            }
        }
        if (draft.email.isNotEmpty()) {
            rows += ContentValues().apply {
                put(ContactsContract.Data.MIMETYPE, CommonDataKinds.Email.CONTENT_ITEM_TYPE)
                put(CommonDataKinds.Email.ADDRESS, draft.email)
                put(CommonDataKinds.Email.TYPE, CommonDataKinds.Email.TYPE_WORK)
            }
        }
        if (draft.website.isNotEmpty()) {
            rows += ContentValues().apply {
                put(ContactsContract.Data.MIMETYPE, CommonDataKinds.Website.CONTENT_ITEM_TYPE)
                put(CommonDataKinds.Website.URL, draft.website)
                put(CommonDataKinds.Website.TYPE, CommonDataKinds.Website.TYPE_WORK)
            }
        }
        if (rows.isNotEmpty()) putParcelableArrayListExtra(ContactsContract.Intents.Insert.DATA, rows)
    }
    return try {
        context.startActivity(intent)
        true
    } catch (e: ActivityNotFoundException) {
        false
    }
}
